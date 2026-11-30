"""The simulation backend: the library drives the RTL (fpga/sim/pbe_sim_top.sv: pbe_axi_host,
the chip and its pins) in a simulator through cocotb (D120).

The library is ordinary blocking code; cocotb runs coroutines. A cocotb test starts the
library's code in a thread with `cocotb.bridge` (`run_blocking` below); each register access
of pbe_axi_host is a `cocotb.resume` call that hands one access to an AXI4-Lite master in
Verilog and waits for it in simulated time. While the thread runs the simulator is paused, so
Python's own speed never shows up in the timing the chip sees (the reverse of the real
boards, where Python is the slow part). The same AxiHostPort driver and Pbe library as on the
boards run unchanged on top.

    @cocotb.test()
    async def t(dut):
        def body():
            chip = sim.open(dut)
            ...                      # blocking library calls
        await sim.run_blocking(body)
"""
try:
    from cocotb import bridge, resume
except ImportError:  # cocotb 2.0 keeps them here
    from cocotb._bridge import bridge, resume
from cocotb.triggers import First, ReadOnly, RisingEdge, Timer, with_timeout
from cocotb.utils import get_sim_time

from ..axi import AxiHostPort
from ..chip import Pbe


class SimMmio:
    """pbe_axi_host's registers through axil_master_bfm (fpga/sim/axil_master_bfm.sv)."""

    def __init__(self, dut):
        self.dut = dut
        self.accesses = 0
        self.unknown_reads = 0

    async def _access(self, we, off, value=0):
        d = self.dut
        await RisingEdge(d.clk)
        d.cmd_we.value = 1 if we else 0
        d.cmd_addr.value = off
        d.cmd_wdata.value = value & 0xFFFFFFFF
        d.cmd_go.value = 1
        await RisingEdge(d.clk)
        d.cmd_go.value = 0
        await RisingEdge(d.cmd_done)
        await ReadOnly()
        self.accesses += 1
        v = d.rsp_data.value
        if not v.is_resolvable:
            # an unknown bit (e.g. MISO while the chip sends an empty FIFO's unknown head, which
            # pbe_v1/README.md allows): hardware would give some value; give 0 and count it
            self.unknown_reads += 1
            return int(str(v).replace("X", "0").replace("x", "0").replace("Z", "0").replace("z", "0"), 2)
        return int(v)

    def read32(self, off):
        return resume(self._access)(False, off)

    def write32(self, off, value):
        resume(self._access)(True, off, value)

    async def _poll(self, off, mask, want, timeout_s):
        t_end = get_sim_time("ns") + timeout_s * 1e9
        while True:
            r = await self._access(False, off)
            if (r & mask) == want or get_sim_time("ns") >= t_end:
                return r
            await Timer(200, "ns")

    def poll(self, off, mask, want, timeout_s):
        return resume(self._poll)(off, mask, want, timeout_s)

    async def _wait_irq(self, timeout_s):
        d = self.dut
        if int(d.irq.value):
            return True
        t = await First(RisingEdge(d.irq), Timer(max(1, int(timeout_s * 1e9)), "ns"))
        return int(d.irq.value) == 1

    def wait_irq_line(self, timeout_s):
        return resume(self._wait_irq)(timeout_s)

    def now(self):
        return get_sim_time("ns") * 1e-9

    async def _sleep(self, s):
        await Timer(max(1, int(s * 1e9)), "ns")

    def sleep(self, s):
        if s > 0:
            resume(self._sleep)(s)


def init_pins(dut, pull=0xFF):
    """The pins' surroundings before the test: pull-ups (bit = 0: pull-down), nothing driven."""
    dut.cmd_go.value = 0
    dut.cmd_we.value = 0
    dut.cmd_addr.value = 0
    dut.cmd_wdata.value = 0
    dut.pull.value = pull
    dut.ext_drive.value = 0
    dut.ext_val.value = 0
    dut.loop01.value = 0
    dut.jumpers.value = 0
    dut.can_and.value = 0
    dut.ext_ui.value = 0b000010   # an external host's pins idle: CS_n high
    dut.usb_start.value = 0


async def wait_reset(dut):
    while str(dut.resetn.value) != "1":
        await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)


def open_port(dut, sck_div=4):
    return AxiHostPort(SimMmio(dut), sck_div=sck_div, timeout_s=0.01)


def open(dut, sck_div=4, reset=True):
    """A Pbe on the simulated pbe_axi_host (call from a bridged thread). reset: start from a
    reset chip (each test gets a fresh one; the simulator keeps running between tests)."""
    port = open_port(dut, sck_div)
    chip = Pbe(port, clk_hz=port.clk_hz)
    if reset:
        chip.reset(forget=True)
    return chip


async def run_blocking(fn, *args, **kwargs):
    """Run blocking library code from a cocotb test."""
    return await bridge(fn)(*args, **kwargs)


def set_pins(dut, drive_mask, values):
    """Drive pins from the outside (call from a bridged thread): bit i of drive_mask drives
    pin i to bit i of values; 0 releases it."""
    async def _set():
        await RisingEdge(dut.clk)
        dut.ext_drive.value = drive_mask & 0xFF
        dut.ext_val.value = values & 0xFF
    resume(_set)()


def jumpers(wires):
    """The `jumpers` value for {to_pin: from_pin} wires."""
    v = 0
    for to, frm in wires.items():
        v |= (8 | (frm & 7)) << (4 * to)
    return v


def set_signal(dut, name, value):
    async def _set():
        await RisingEdge(dut.clk)
        getattr(dut, name).value = value
    resume(_set)()


def get_signal(dut, name):
    async def _get():
        return int(getattr(dut, name).value)
    return resume(_get)()
