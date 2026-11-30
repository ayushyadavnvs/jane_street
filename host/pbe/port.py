"""The host-port interface every backend implements (D122).

A port moves SPI transactions to and from the chip's host port and knows the time:

    transact(wr, nread) -> bytes   CS_n low, send `wr` (command byte first), then clock in
                                   `nread` bytes (sending 0x00), CS_n high
    set_quad(on)                   lanes for the following transactions (the chip switches at
                                   CS_n high after its HOSTCFG write; Pbe.set_quad does both)
    recover()                      8 SCK pulses with CS_n high (the chip back to single lane)
    irq() -> bool                  the chip's IRQ pin (uo_out[1], while CS_n is high)
    wait_irq(timeout_s) -> bool    until IRQ is high or the timeout; True if it is
    chip_reset(hold)               drive the chip's rst_n (low while hold), if the port can
    uo_out() -> int                the chip's 8 outputs (status pins), if the port can see them
    now() -> float                 seconds (the simulator's time in simulation)
    sleep(s)

Backends: pbe.axi.AxiHostPort over a register window (pbe.backends.zynq on the boards,
pbe.backends.sim in simulation) and host/micropython/pbe_tt.py on the RP2350 demo board.
This base class gives the defaults; it has no imports so MicroPython can use it as is.
"""


class HostPort:
    quad = False

    def transact(self, wr, nread=0):
        raise NotImplementedError

    def set_quad(self, on):
        self.quad = bool(on)

    def recover(self):
        raise NotImplementedError

    def irq(self):
        raise NotImplementedError

    def wait_irq(self, timeout_s):
        t_end = self.now() + timeout_s
        while not self.irq():
            if self.now() >= t_end:
                return False
            self.sleep(min(50e-6, max(0.0, t_end - self.now())))
        return True

    def chip_reset(self, hold):
        raise NotImplementedError("this port cannot reset the chip")

    def uo_out(self):
        raise NotImplementedError("this port cannot see uo_out")

    def now(self):
        raise NotImplementedError

    def sleep(self, s):
        raise NotImplementedError

    def close(self):
        pass
