"""The RP2350 demo board's MicroPython module (host/micropython/pbe_tt.py) against the RTL: its
bit-banging host port (BitBangPort, the same code that runs on the board) drives the simulated
chip pin by pin through pbe_axi_host's EXT_HOST pins (pbe_sim_top's ext_ui), as the RP2350's
GPIO17-22 drive ui_in[0..5] and GPIO33-40 read uo_out (D128). The pbe library above it is the
one the board runs."""
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from pbe import Image, protocols, regs as R
from pbe import axi
from pbe.backends import sim

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "micropython"))
import pbe_tt  # noqa: E402

try:
    from cocotb import resume
except ImportError:
    from cocotb._bridge import resume


class SimPins:
    """The demo board's pins in simulation: ui_in[5:0] through ext_ui, uo_out read directly.
    Each pin change happens at a falling edge and takes one chip clock; wait() is the half period (5 clocks: SCK about
    4.6 MHz, under the chip's clk / 8)."""

    def __init__(self, dut, axi_port, half=5):
        self.dut, self.axi, self.half = dut, axi_port, half
        self.ui = 0b000010
        self.writes = 0

    def write_ui(self, value, mask):
        self.ui = (self.ui & ~mask) | (value & mask)
        v = self.ui & 0x3F

        async def _w():
            await FallingEdge(self.dut.clk)      # pins change between rising edges (BUG-102)
            self.dut.ext_ui.value = v
            await ClockCycles(self.dut.clk, 1)
        resume(_w)()
        self.writes += 1

    def read_uo(self):
        async def _r():
            return int(self.dut.uo_out.value)
        return resume(_r)()

    def wait(self):
        async def _w():
            await ClockCycles(self.dut.clk, self.half)
        resume(_w)()

    def reset(self, hold):
        self.axi.chip_reset(hold)

    def now(self):
        return self.axi.now()

    def sleep(self, s):
        self.axi.sleep(s)


def open_rp(dut):
    """The chip as the demo board sees it: reset through pbe_axi_host, which then hands the
    host port to the external pins."""
    from pbe.chip import Pbe
    ap = sim.open_port(dut)
    ap.chip_reset(True)
    ap.sleep(1e-6)
    ap.chip_reset(False)
    ap.set_ext_host(True)
    pins = SimPins(dut, ap)
    port = pbe_tt.BitBangPort(pins)
    return Pbe(port), pins


@cocotb.test()
async def rp2350_bitbang(dut):
    sim.init_pins(dut)
    await sim.wait_reset(dut)
    dut.loop01.value = 1
    img = Image.assemble("uart_tx@0:0", "uart_rx@1:0")

    def body():
        chip, pins = open_rp(dut)
        # registers, auto-increment
        chip.write(R.eng(0, R.E_CLKDIV_L), 0x34, 0x12)
        assert chip.read(R.eng(0, R.E_CLKDIV_L), 2) == b"\x34\x12"
        # a program load (both memories, 1024 bytes) and the pointer readback
        chip.load(img)
        # the UART loopback
        protocols.uart_tx(chip, 0, 0, 1_000_000)
        protocols.uart_rx(chip, 1, 1, 1_000_000)
        chip.run(e0=True, e1=True)
        chip.engine(0).send(b"RP2350")
        got = chip.engine(1).recv(6, timeout=1e-3)
        # quad mode, and a flow-controlled burst (pbe_tt's TX-full check)
        chip.set_quad(True)
        assert chip.read(R.eng(0, R.E_CLKDIV_L), 1) == b"\x1d"     # 60 MHz / (2 x 1 MBd) - 1
        chip.engine(0).stream(b"0123456789abcdefghij")              # 20 bytes > the FIFO
        got2 = chip.engine(1).recv(16, timeout=1e-3)
        got2 += chip.engine(1).recv(4, timeout=1e-3)
        # the chip reset (as when the design is deselected): reload() restores it
        pins.reset(True)
        pins.sleep(1e-6)
        pins.reset(False)
        assert chip.lost_state()
        chip.reload()
        chip.engine(0).send(b"again")
        got3 = chip.engine(1).recv(5, timeout=1e-3)
        return got, got2, got3, pins.writes

    got, got2, got3, writes = await sim.run_blocking(body)
    assert got == b"RP2350", got
    assert got2 == b"0123456789abcdefghij", got2
    assert got3 == b"again", got3
    dut._log.info("RP2350 bit-bang: %d pin writes; registers, program load, UART, quad, flow "
                  "control and reload all through the module's BitBangPort", writes)
