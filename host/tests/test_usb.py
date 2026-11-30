"""The USB example's firmware (host/examples/usb_device.py) enumerated by tb_usb's USB host
model (pbe_v1/test/usb_host_model.svh via fpga/sim/usb_host_bench.sv), through the pbe
library, pbe_axi_host and the chip (D121)."""
import cocotb

from pbe.backends import sim
from usb_device import UsbDevice


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def usb_enumeration(dut):
    sim.init_pins(dut, pull=0xFD)  # D- (pin 0): the device's 1.5 kohm pull-up; D+: the host's pull-down
    await sim.wait_reset(dut)
    stages = []

    def body():
        chip = sim.open(dut)
        dev = UsbDevice(chip, engine=0, pin_base=0, log=lambda s: dut._log.info("fw: %s", s))
        dev.start()
        sim.set_signal(dut, "usb_start", 1)

        def finished():
            st = sim.get_signal(dut, "usb_stage")
            if not stages or stages[-1] != st:
                stages.append(st)
            return sim.get_signal(dut, "usb_done") == 1

        dev.run(until=finished)
        return dev

    dev = await sim.run_blocking(body)
    errors = int(dut.usb_errors.value)
    dut._log.info("firmware: %d SETUPs, %d ACKs, %d records (up to %d at once), %d resends, "
                  "%d bus resets, %d bad records; host model stages %s",
                  dev.setups, dev.acks, dev.records, dev.max_pile, dev.resends, dev.resets,
                  dev.bad, stages)
    assert errors == 0, "the USB host model counted %d error(s)" % errors
    assert dev.resends >= 1, "the lost ACK was not answered by a resend"
    assert dev.resets >= 1, "no bus reset seen"
    assert dev.setups >= 9
