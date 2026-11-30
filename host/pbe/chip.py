"""The chip seen from its host port: registers, program loading, engines, FIFOs, flags, IRQ,
quad mode, and reload() after the chip has lost its state (D122, D123).

Written for both CPython and MicroPython (no imports beyond the package's own modules).

    chip = Pbe(port)                       # any pbe.port.HostPort
    chip.load(Image.from_hex("uart.hex"))  # both engines' memories
    e0 = chip.engine(0)
    e0.configure(clkdiv=59, pin_base=0, shift=0, start_pc=0)
    e0.start()
    e0.send(b"hello")
    chip.engine(1).recv(5, timeout=0.01)

The library keeps a copy of everything that configures the chip (program memories,
configuration registers, pin owners, links, quad mode, which engines run). The Tiny Tapeout
demo board powers a deselected design down, and any reset clears the chip: `lost_state()`
compares the readable configuration registers with the copy, and `reload()` writes it all
again and restarts the engines that were running. Runtime state (FIFO contents, flags, CRC
and error counters, the program counters) is not restored: a protocol restarts from its
program's first word, as after its first start.
"""
from . import regs as R
from .image import Image, PM_WORDS


class PbeError(Exception):
    pass


class Timeout(PbeError):
    """A wait ran out. args: (message, the bytes that did arrive, if any)."""

    @property
    def data(self):
        return self.args[1] if len(self.args) > 1 else b""


class Engine:
    """Engine e (0 or 1)."""

    def __init__(self, chip, e):
        self.chip = chip
        self.e = e

    # ---- configuration ----
    def configure(self, clkdiv=None, pin_base=None, jmp_pin=None, shift=None, start_pc=None,
                  flag_base=None, crc_poly=None, crc_cfg=None, crc_cfg2=None, timeout=None,
                  line_cfg=None, line=None, sync=None, crc_good=None, line2=None):
        """Write the given settings (None leaves a register as it is).

        clkdiv: tick every (clkdiv + 1) clocks; shift: [0] OUT msb first, [1] IN msb first;
        crc_poly / crc_good: up to 32 bits (the upper 16 go to the second page);
        line, sync, line2: the line coder (pbe_v1/README.md)."""
        c, e = self.chip, self.e
        if clkdiv is not None:
            c.write(R.eng(e, R.E_CLKDIV_L), clkdiv & 0xFF, (clkdiv >> 8) & 0xFF)
        for off, v in ((R.E_PIN_BASE, pin_base), (R.E_JMP_PIN, jmp_pin), (R.E_SHIFT, shift),
                       (R.E_START_PC, start_pc), (R.E_FLAG_BASE, flag_base),
                       (R.E_CRC_CFG, crc_cfg), (R.E_LINE_CFG, line_cfg)):
            if v is not None:
                c.write(R.eng(e, off), v)
        if crc_poly is not None:
            c.write(R.eng(e, R.E_CRC_POLY_L), crc_poly & 0xFF, (crc_poly >> 8) & 0xFF)
            c.write(R.page2(e, R.P_CRC_POLY_2), (crc_poly >> 16) & 0xFF, (crc_poly >> 24) & 0xFF)
        if timeout is not None:
            c.write(R.eng(e, R.E_TIMEOUT_L), timeout & 0xFF, (timeout >> 8) & 0xFF)
        if line is not None:
            c.write(R.page2(e, R.P_LINE), line)
        if sync is not None:
            c.write(R.page2(e, R.P_SYNC), sync)
        if crc_good is not None:
            c.write(R.page2(e, R.P_CRC_GOOD_L), crc_good & 0xFF, (crc_good >> 8) & 0xFF)
            c.write(R.page2(e, R.P_CRC_GOOD_2), (crc_good >> 16) & 0xFF, (crc_good >> 24) & 0xFF)
        if line2 is not None:
            c.write(R.page2(e, R.P_LINE2), line2)
        if crc_cfg2 is not None:
            c.write(R.page2(e, R.P_CRC_CFG2), crc_cfg2)

    def settings(self):
        """The engine's readable configuration, read from the chip."""
        c, e = self.chip, self.e
        # +6 is the FIFO (streaming: a burst would stop there and pop it): two reads around it
        b = c.read(R.eng(e, 0), 6) + b"\0\0" + c.read(R.eng(e, 8), 8)
        p = c.read(R.page2(e, 0), 14)
        return {
            "clkdiv": b[0] | (b[1] << 8), "pin_base": b[2], "jmp_pin": b[3], "shift": b[4],
            "start_pc": b[5], "flag_base": b[8], "crc_cfg": b[11],
            "timeout": b[12] | (b[13] << 8), "line_cfg": b[14],
            "line": p[0], "sync": p[1], "crc_good": p[2] | (p[3] << 8) | (p[10] << 16) | (p[11] << 24),
            "line2": p[4], "crc_cfg2": p[12],
        }

    # ---- run control ----
    def start(self, restart=True):
        self.chip._set_run(self.e, True, restart)

    def stop(self):
        self.chip._set_run(self.e, False, False)

    def restart(self):
        self.chip._set_run(self.e, self.chip.running(self.e), True)

    @property
    def running(self):
        return self.chip.running(self.e)

    def flush(self):
        """Empty both FIFOs of this engine (CTRL flush)."""
        self.chip._ctrl_pulse(0x40 << self.e)

    def tx_flush(self):
        """Empty only the TX FIFO (TX_FLUSH)."""
        self.chip.write(R.TX_FLUSH, 1 << self.e)

    # ---- FIFOs ----
    def rx_count(self):
        return self.chip.read(R.RX_COUNT0 + self.e)[0]

    def tx_count(self):
        return self.chip.read(R.TX_COUNT0 + self.e)[0]

    def send(self, data, timeout=1.0):
        """Queue bytes in the TX FIFO, waiting for room (16 bytes) as the engine takes them."""
        data = bytes(data)
        c = self.chip
        t_end = c.port.now() + timeout
        i = 0
        while i < len(data):
            room = R.FIFO_BYTES - self.tx_count()
            if room <= 0:
                if c.port.now() > t_end:
                    raise Timeout("engine %d: TX FIFO stayed full" % self.e)
                c.port.sleep(c.poll_s)
                continue
            k = min(room, len(data) - i)
            c.write(R.fifo(self.e), *data[i:i + k])
            i += k

    def stream(self, data, timeout=1.0):
        """Send bytes at the engine's own pace in as few transactions as possible: one burst
        with the port's hardware flow control (pbe_axi_host FLOW, the RP2350 module's TX-full
        pin check), else send() (TX_COUNT, 16 bytes at a time). For Ethernet and WS2812."""
        port = self.chip.port
        if hasattr(port, "set_flow"):
            port.set_flow(1 << self.e)
            try:
                port.transact(bytes([0x80 | R.fifo(self.e)]) + bytes(data), 0)
            finally:
                port.set_flow(0)
        else:
            self.send(data, timeout)

    def recv_available(self):
        """Every byte waiting in the RX FIFO (RX_COUNT, then one burst of that many)."""
        n = self.rx_count()
        if n == 0:
            return b""
        return self.chip.read(R.fifo(self.e), n)

    def recv(self, n, timeout=1.0):
        """Exactly n bytes from the RX FIFO, or Timeout (with what came, in .data)."""
        c = self.chip
        t_end = c.port.now() + timeout
        out = bytearray()
        while len(out) < n:
            cnt = self.rx_count()
            if cnt:
                out += c.read(R.fifo(self.e), min(cnt, n - len(out)))
                continue
            if c.port.now() > t_end:
                raise Timeout("engine %d: %d of %d bytes received" % (self.e, len(out), n), bytes(out))
            c.port.sleep(c.poll_s)
        return bytes(out)

    def wait_tx_empty(self, timeout=1.0):
        c = self.chip
        t_end = c.port.now() + timeout
        while self.tx_count():
            if c.port.now() > t_end:
                raise Timeout("engine %d: TX FIFO did not drain" % self.e)
            c.port.sleep(c.poll_s)

    # ---- status ----
    def status(self):
        return self.chip.read(R.eng(self.e, R.E_STATUS))[0]

    def clear_status(self, bits):
        """Write STATUS: R.STW_* bits (restart the CRC, clear sticky bits)."""
        self.chip.write(R.eng(self.e, R.E_STATUS), bits)

    def crc(self):
        """The CRC unit's current value (32 bits)."""
        c, e = self.chip, self.e
        lo = c.read(R.eng(e, R.E_CRC_POLY_L), 2)
        hi = c.read(R.page2(e, R.P_CRC_POLY_2), 2)
        return lo[0] | (lo[1] << 8) | (hi[0] << 16) | (hi[1] << 24)

    def can_counters(self):
        """(TEC, REC, state) of the CAN coder; state [0] TEC bit 8, [1] error-passive, [2] bus-off."""
        b = self.chip.read(R.page2(self.e, R.P_CAN_TEC), 3)
        return b[0], b[1], b[2]

    # ---- flags, relative to this engine (FLAG n = physical (FLAG_BASE + n) mod 8) ----
    def _phys(self, n):
        base = self.chip._shadow.get(R.eng(self.e, R.E_FLAG_BASE), 4 * self.e)
        return (base + n) % 8

    def flag_set(self, n):
        self.chip.write(R.FLAG_SET, 1 << self._phys(n))

    def flag_clear(self, n):
        self.chip.write(R.FLAG_CLR, 1 << self._phys(n))

    def flag(self, n):
        return bool(self.chip.read(R.FLAGS)[0] & (1 << self._phys(n)))

    # ---- the engine-to-engine link (D102) ----
    def link(self, on=True, flush=False):
        self.chip.write(R.eng(self.e, R.E_LINK), (1 if on else 0) | (2 if flush else 0))

    # ---- program memory ----
    def write_words(self, word, words):
        """Write words into this engine's memory from `word` on (one burst)."""
        self.chip.write_program(self.e, word, words)


class Pbe:
    """The chip on a host port."""

    def __init__(self, port, clk_hz=R.CLK_HZ, poll_s=20e-6):
        self.port = port
        self.clk_hz = clk_hz
        self.poll_s = poll_s
        self._shadow = {}            # configuration register -> last value written
        self._pmem = [None, None]    # each engine's memory as last written (lists of 256 words)
        self._run = 0                # CTRL run bits
        self._links = {}             # LINK register -> on
        self._quad = False
        self.engines = (Engine(self, 0), Engine(self, 1))
        self._config_addrs = set(a for a, _ in R.config_registers())

    def engine(self, e):
        return self.engines[e]

    # ---- raw register access ----
    def write(self, addr, *data):
        """One write transaction: data bytes to addr (auto-increment, or streaming)."""
        if len(data) == 1 and not isinstance(data[0], int):
            data = tuple(data[0])
        if not data:
            return
        self.port.transact(bytes([0x80 | (addr & 0x7F)]) + bytes(data), 0)
        self._remember(addr, data)

    def read(self, addr, n=1):
        """One read transaction of n bytes from addr (auto-increment, or streaming)."""
        return self.port.transact(bytes([addr & 0x7F]), n)

    def read_reg(self, addr):
        return self.read(addr)[0]

    def write_reg(self, addr, value):
        self.write(addr, value & 0xFF)

    def _remember(self, addr, data):
        if addr in R.STREAMING:
            if addr == R.PM_DATA:
                self._remember_pm(data)
            return
        for i, v in enumerate(data):
            a = (addr + i) & 0x7F
            if a in self._config_addrs:
                self._shadow[a] = v
            elif a == R.CTRL:
                self._run = v & 3
            elif a in (R.eng(0, R.E_LINK), R.eng(1, R.E_LINK)):
                self._links[a] = v & 1
            elif a == R.PM_ADDR:
                self._pm_ptr = (getattr(self, "_pm_ptr", 0) & 0x300) | v
            elif a == R.PM_ADDR_H:
                self._pm_ptr = (getattr(self, "_pm_ptr", 0) & 0xFF) | ((v & 3) << 8)

    def _remember_pm(self, data):
        ptr = getattr(self, "_pm_ptr", 0)
        e = (ptr >> 9) & 1
        mem = self._pmem[e]
        if mem is None:
            mem = self._pmem[e] = [0] * PM_WORDS
        p = ptr & 0x1FF
        for b in data:
            w = p >> 1
            if p & 1:
                mem[w] = (mem[w] & 0xFF00) | b
            else:
                mem[w] = (mem[w] & 0x00FF) | (b << 8)
            p = (p + 1) & 0x1FF
        self._pm_ptr = (e << 9) | p

    # ---- program memory ----
    def write_program(self, e, word, words):
        """Write words into engine e's memory from `word` on, in one PM_DATA burst."""
        self.write(R.PM_ADDR_H, ((e & 1) << 1) | ((word >> 7) & 1))
        self.write(R.PM_ADDR, (word & 0x7F) << 1)
        data = bytearray()
        for w in words:
            data.append((w >> 8) & 0xFF)
            data.append(w & 0xFF)
        self.write(R.PM_DATA, data)

    def load(self, image, engines=None, verify=True):
        """Write whole program memories from an Image (or a hex file's path).

        Each engine's 256 words are streamed in one burst, so no word is left unknown. The
        program memory has no read port; with verify, the byte pointer is read back after each
        burst (it must have wrapped to word 0, high byte, of the same engine: 512 bytes
        arrived)."""
        if not isinstance(image, Image):
            image = Image.from_hex(image)
        if engines is None:
            engines = image.engines or (0, 1)
        for e in engines:
            self.write_program(e, 0, image.engine_words(e))
            if verify:
                lo, hi = self.read(R.PM_ADDR)[0], self.read(R.PM_ADDR_H)[0]
                if lo != 0 or hi != (e << 1):
                    raise PbeError("program load: pointer %02x%02x after engine %d's burst"
                                   % (hi, lo, e))

    # ---- control ----
    def running(self, e):
        return bool(self._run & (1 << e))

    def _set_run(self, e, on, restart):
        run = (self._run & ~(1 << e)) | ((1 if on else 0) << e)
        self.write(R.CTRL, run | ((0x10 << e) if restart else 0))

    def _ctrl_pulse(self, bits):
        self.write(R.CTRL, self._run | bits)

    def run(self, e0=None, e1=None, restart=True):
        """Start/stop both engines in one write (None: leave as is)."""
        run = self._run
        rs = 0
        for e, v in ((0, e0), (1, e1)):
            if v is not None:
                run = (run & ~(1 << e)) | ((1 if v else 0) << e)
                if v and restart:
                    rs |= 0x10 << e
        self.write(R.CTRL, run | rs)

    def stop_all(self):
        self.write(R.CTRL, 0)

    def pin_owner(self, mask):
        """Bit i = 1 gives pin i to engine 1."""
        self.write(R.PIN_OWN, mask)

    def pins(self):
        """The protocol pins' levels (PINS)."""
        return self.read(R.PINS)[0]

    def status(self):
        return self.read(R.STATUS)[0]

    def counts(self):
        """(rx0, rx1, tx0, tx1): the FIFO byte counts, read in one transaction."""
        b = self.read(R.RX_COUNT0, 4)
        return b[0], b[1], b[2], b[3]

    # ---- flags and IRQ ----
    def flags(self):
        return self.read(R.FLAGS)[0]

    def flags_set(self, mask):
        self.write(R.FLAG_SET, mask)

    def flags_clear(self, mask):
        self.write(R.FLAG_CLR, mask)

    def irq_pending(self):
        """IRQ register: [e] engine e raised an interrupt."""
        return self.read(R.IRQ)[0]

    def irq_clear(self, mask=3):
        self.write(R.IRQ, mask)

    def wait_irq(self, timeout):
        return self.port.wait_irq(timeout)

    # ---- quad host mode (D89) ----
    def set_quad(self, on):
        """Switch the host port to 4 lanes (or back): the chip's HOSTCFG and the port."""
        on = bool(on)
        if on == self._quad:
            return
        self.write(R.HOSTCFG, 1 if on else 0)  # the chip switches at this CS_n high
        self.port.set_quad(on)
        self._quad = on
        if self.read(R.HOSTCFG)[0] != (1 if on else 0):
            raise PbeError("quad mode: HOSTCFG did not read back")

    @property
    def quad(self):
        return self._quad

    def recover(self):
        """Back to single lane whatever mode the chip is in (8 SCK pulses, CS_n high)."""
        self.port.recover()
        self.port.set_quad(False)
        self._quad = False

    # ---- reset, lost state, reload ----
    def reset(self, forget=False):
        """Pulse the chip's reset (if the port can). forget=True also drops the library's copy
        of the configuration; otherwise reload() can restore it."""
        self.port.chip_reset(True)
        self.port.sleep(1e-6)
        self.port.chip_reset(False)
        self.port.sleep(1e-6)
        self.port.set_quad(False)
        if forget:
            self._shadow = {}
            self._pmem = [None, None]
            self._run = 0
            self._links = {}
            self._quad = False

    def lost_state(self):
        """True if the chip no longer holds the configuration this library wrote (it was reset
        or powered down). Compares every readable configuration register, quad mode included;
        in quad mode an unreset chip answers in quad, a reset one does not."""
        if self._quad:
            try:
                if self.read(R.HOSTCFG)[0] != 1:
                    return True
            except Exception:
                return True
        expect = {}
        for a, readable in R.config_registers():
            if readable:
                v = self._shadow.get(a, R.RESET_VALUE.get(a, 0))
                expect[a] = v & R.READ_MASK.get(a, 0xFF)
        # (bursts that stop short of the FIFO data registers 0x16 and 0x26, which stream)
        for base, n in ((0x03, 1), (0x10, 6), (0x18, 8), (0x20, 6), (0x28, 8), (0x30, 14),
                        (0x40, 14)):
            got = self.read(base, n)
            for i in range(n):
                a = base + i
                if a in expect and got[i] != expect[a]:
                    return True
        if self.read(R.CTRL)[0] & 3 != self._run:
            return True
        return False

    def reload(self):
        """Write everything again after the chip lost its state (power-down, reset): program
        memories, configuration registers, pin owners, links, quad mode; then restart the
        engines that were running. FIFOs and flags start empty."""
        self.port.recover()            # whatever mode the port was in
        self.port.set_quad(False)
        quad, self._quad = self._quad, False
        run = self._run
        self.write(R.CTRL, 0)
        for e in (0, 1):
            if self._pmem[e] is not None:
                self.write_program(e, 0, list(self._pmem[e]))
        shadow = dict(self._shadow)
        for a in sorted(shadow):
            self.write(a, shadow[a])
        for a in sorted(self._links):
            self.write(a, self._links[a])
        self.write(R.CTRL, 0xC0)       # flush both engines' FIFOs
        if run:
            self.write(R.CTRL, run | (run << 4))
        self._run = run
        if quad:
            self.set_quad(True)

    def ensure(self):
        """reload() if the chip lost its state; returns True if it did."""
        if self.lost_state():
            self.reload()
            return True
        return False
