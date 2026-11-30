"""pbe: host library for the Programmable Bit Engine (D122).

One API over three backends: the FPGA boards' ARM Linux (pbe.backends.zynq, through
pbe_axi_host), the RTL in simulation (pbe.backends.sim, cocotb) and the Tiny Tapeout RP2350
demo board (host/micropython/pbe_tt.py, which reuses chip.py, regs.py, image.py and port.py).
"""
from .chip import Engine, Pbe, PbeError, Timeout
from .image import Image
from .port import HostPort
from . import regs

__all__ = ["Pbe", "Engine", "PbeError", "Timeout", "Image", "HostPort", "regs", "connect"]


def connect(backend="zynq", **kwargs):
    """A Pbe on a backend: "zynq" (base=, uio=, sck_div=) or "sim" (dut=, sck_div=)."""
    if backend == "zynq":
        from .backends import zynq
        return zynq.open(**kwargs)
    if backend == "sim":
        from .backends import sim
        return sim.open(**kwargs)
    raise ValueError("unknown backend %r (the RP2350 uses host/micropython/pbe_tt.py)" % backend)
