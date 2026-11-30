"""The pbe library against the RTL (fpga/sim/pbe_sim_top.sv) through the sim backend:
register access, program load, a UART loopback between the engines, quad mode, reload after a
reset, the peripheral's long transactions and RP2350-like SCK rates (D120)."""
import cocotb

from pbe import Image, protocols, regs as R
from pbe.axi import AxiError
from pbe.backends import sim

BAUD = 1_000_000


def uart_image():
    return Image.assemble("uart_tx@0:0", "uart_rx@1:8")


def uart_setup(chip, img):
    chip.load(img)
    protocols.uart_tx(chip, 0, pin=0, baud=BAUD, start_pc=0)
    protocols.uart_rx(chip, 1, pin=1, baud=BAUD, start_pc=8)
    chip.run(e0=True, e1=True)


def uart_roundtrip(chip, data):
    e0, e1 = chip.engine(0), chip.engine(1)
    got = bytearray()
    i = 0
    while i < len(data):
        e0.send(data[i:i + 8])
        got += e1.recv(len(data[i:i + 8]), timeout=0.002)
        i += 8
    return bytes(got)


def peek_pmem(dut, e, word):
    mem = dut.u_core.u_chip.u_pmem.u_sram1.mem if e else dut.u_core.u_chip.u_pmem.u_sram0.mem
    return int(mem[word].value)


async def start(dut, pull=0xFF):
    sim.init_pins(dut, pull)
    await sim.wait_reset(dut)


@cocotb.test()
async def registers(dut):
    """Register writes and reads, auto-increment, readback masks, the peripheral's ID."""
    await start(dut)

    def body():
        chip = sim.open(dut)
        port = chip.port
        assert port.clk_hz == 60_000_000, port.clk_hz
        assert port.depth == 2048, port.depth
        chip.write(R.eng(0, R.E_CLKDIV_L), 0xA5, 0x5A)
        chip.write(R.eng(1, R.E_START_PC), 200)
        chip.pin_owner(0xC3)
        assert chip.read(R.eng(0, R.E_CLKDIV_L), 2) == bytes([0xA5, 0x5A])
        assert chip.read_reg(R.eng(1, R.E_START_PC)) == 200
        assert chip.read_reg(R.PIN_OWN) == 0xC3
        assert chip.read_reg(R.eng(1, R.E_FLAG_BASE)) == 4      # reset value
        chip.write(R.eng(0, R.E_PIN_BASE), 0xFF)
        assert chip.read_reg(R.eng(0, R.E_PIN_BASE)) == 7       # 3 bits stored
        chip.engine(0).configure(timeout=0x0F0E, line_cfg=0x45, crc_cfg=0x8E, sync=0xD5)
        chip.write(R.fifo(0), 0x99)    # a byte in the TX FIFO: a burst through +6 would stall there
        s = chip.engine(0).settings()
        assert s["clkdiv"] == 0x5AA5 and s["pin_base"] == 7, s
        assert s["flag_base"] == 0 and s["timeout"] == 0x0F0E and s["line_cfg"] == 0x45, s
        assert s["crc_cfg"] == 0x8E and s["sync"] == 0xD5, s
        assert chip.engine(0).tx_count() == 1
        chip.flags_set(0x81)
        assert chip.flags() == 0x81
        chip.flags_clear(0x01)
        assert chip.flags() == 0x80
        assert not chip.lost_state()
        return port.mmio.accesses

    n = await sim.run_blocking(body)
    dut._log.info("register test: %d AXI accesses", n)


@cocotb.test()
async def program_load(dut):
    """Both memories loaded in one burst each: the pointer readback, and the words in the
    FPGA SRAM model match the image. Then a single-word rewrite (as the USB firmware does)."""
    await start(dut)
    img = uart_image()

    def body():
        chip = sim.open(dut)
        chip.load(img, engines=(0, 1), verify=True)
        chip.write_program(0, 6, [0x9123])
        return chip

    chip = await sim.run_blocking(body)
    for e in (0, 1):
        for w in range(256):
            want = img.words[e * 256 + w]
            if e == 0 and w == 6:
                want = 0x9123
            got = peek_pmem(dut, e, w)
            assert got == want, "engine %d word %d: %04x, image %04x" % (e, w, got, want)
    assert chip._pmem[0][6] == 0x9123 and chip._pmem[1][8] == img.words[256 + 8]
    dut._log.info("512 words loaded and checked in the memories")


@cocotb.test()
async def uart_loopback(dut):
    """uart_tx on engine 0 (pin 0) into uart_rx on engine 1 (pin 1), a wire from pin 0 to 1."""
    await start(dut)
    dut.loop01.value = 1
    img = uart_image()
    data = bytes([0x55, 0xA3, 0x00, 0xFF, 0x0F, 0x80]) + bytes(range(0x30, 0x50))

    def body():
        chip = sim.open(dut)
        uart_setup(chip, img)
        return uart_roundtrip(chip, data)

    got = await sim.run_blocking(body)
    assert got == data, got.hex()
    dut._log.info("UART loopback: %d bytes at %d baud", len(data), BAUD)


@cocotb.test()
async def quad_mode(dut):
    """Quad host mode (D89): switch, register access and a program load in quad, the UART
    loopback in quad, back to single by writing HOSTCFG, and by the 8-pulse recovery."""
    await start(dut)
    dut.loop01.value = 1
    img = uart_image()
    data = bytes(range(16))

    def body():
        chip = sim.open(dut)
        chip.set_quad(True)
        assert chip.quad and chip.read_reg(R.HOSTCFG) == 1
        chip.write(R.eng(0, R.E_TIMEOUT_L), 0x34, 0x12)
        assert chip.read(R.eng(0, R.E_TIMEOUT_L), 2) == bytes([0x34, 0x12])
        t0 = chip.port.now()
        uart_setup(chip, img)          # the program load happens in quad mode
        t_quad = chip.port.now() - t0
        assert uart_roundtrip(chip, data) == data
        chip.set_quad(False)
        assert chip.read_reg(R.HOSTCFG) == 0
        chip.set_quad(True)
        # the port forgets (a host restart): the recovery works whatever the chip's mode
        chip.recover()
        assert chip.read_reg(R.HOSTCFG) == 0
        assert chip.read(R.eng(0, R.E_TIMEOUT_L), 2) == bytes([0x34, 0x12])
        t0 = chip.port.now()
        chip.load(img)
        t_single = chip.port.now() - t0
        return t_quad, t_single

    t_quad, t_single = await sim.run_blocking(body)
    dut._log.info("program load + UART setup in quad: %.1f us; load alone in single: %.1f us",
                  t_quad * 1e6, t_single * 1e6)
    assert t_quad < t_single


@cocotb.test()
async def reload_after_reset(dut):
    """The chip reset by pbe_axi_host (as a deselected design on the demo board is powered
    down): lost_state() sees it, reload() restores programs, settings, quad mode and running
    engines, and the UART loopback works again without the test repeating its setup."""
    await start(dut)
    dut.loop01.value = 1
    img = uart_image()

    def body():
        chip = sim.open(dut)
        uart_setup(chip, img)
        chip.set_quad(True)
        assert uart_roundtrip(chip, b"before") == b"before"
        assert not chip.lost_state()
        chip.port.chip_reset(True)
        chip.port.sleep(2e-6)
        chip.port.chip_reset(False)
        chip.port.sleep(1e-6)
        lost = chip.lost_state()
        assert lost, "a reset chip was not noticed"
        assert chip.ensure()           # reload()
        assert chip.quad and chip.running(0) and chip.running(1)
        assert not chip.lost_state()
        assert uart_roundtrip(chip, b"after reload") == b"after reload"
        assert chip.read_reg(R.eng(1, R.E_START_PC)) == 8

    await sim.run_blocking(body)


@cocotb.test()
async def long_and_slow(dut):
    """pbe_axi_host details: a transaction longer than its FIFOs (the sequencer waits for data
    with SCK low), SCK at the RP2350's likely rate (as slow as 1 MHz), XFER while busy is
    refused, and the chip's IRQ seen through the peripheral."""
    await start(dut)

    def body():
        chip = sim.open(dut)
        port = chip.port
        # 3000-byte write burst into engine 0's program memory (wraps every 512 bytes)
        data = bytes((i * 7) & 0xFF for i in range(3000))
        chip.write(R.PM_ADDR_H, 0)
        chip.write(R.PM_ADDR, 0)
        port.transact(bytes([0x80 | R.PM_DATA]) + data, 0)
        assert chip.read_reg(R.PM_ADDR) == (3000 % 512) & 0xFF
        # a 2500-byte read (more than the RX FIFO): PM_DATA streams and reads as 0
        got = port.transact(bytes([R.PM_DATA]), 2500)
        assert got == bytes(2500)
        assert port.mmio.unknown_reads == 0
        # slower SCK
        hz = port.set_sck_hz(1_000_000)
        assert abs(hz - 1e6) < 1e5, hz
        chip.write(R.eng(1, R.E_CLKDIV_L), 0x11)
        assert chip.read_reg(R.eng(1, R.E_CLKDIV_L)) == 0x11
        port.set_sck_div(4)
        # XFER while busy: refused and flagged
        from pbe import axi
        port.mmio.write32(axi.TXDATA, 0x00)
        port.mmio.write32(axi.XFER, 1 | (1 << 16))
        port.mmio.write32(axi.XFER, 1 | (1 << 16))
        st = port._wait_idle()
        assert st & axi.ST_ERR, hex(st)
        port.mmio.write32(axi.IRQSTAT, 3)
        port.mmio.write32(axi.CTRL, axi.CTRL_RX_FLUSH | port._ctrl)
        assert not port.status() & axi.ST_ERR
        # the chip's IRQ: an engine program that raises it (FLAG 0, IRQ)
        from pbe.tools import assemble_text
        irq_img = Image.from_hex_text(assemble_text("FLAG 0, IRQ\nstay: JMP stay\n"))
        chip.write_program(0, 0, irq_img.engine_words(0)[:2])
        chip.engine(0).configure(clkdiv=0, start_pc=0)
        assert not port.irq()
        chip.engine(0).start()
        assert chip.wait_irq(1e-4)
        assert chip.irq_pending() & 1
        chip.irq_clear(1)
        assert not port.irq()

    await sim.run_blocking(body)


@cocotb.test()
async def flow_control(dut):
    """A 64-byte burst into engine 0's 16-byte TX FIFO in one transaction: with pbe_axi_host's
    flow control (Engine.stream) every byte goes out on the UART; without it bytes are lost."""
    from helpers import UartMonitor
    await start(dut)
    img = uart_image()
    data = bytes((i * 37 + 5) & 0xFF for i in range(64))
    mon = UartMonitor(dut, 0, BAUD)

    def body():
        chip = sim.open(dut)
        chip.load(img)
        protocols.uart_tx(chip, 0, pin=0, baud=BAUD, start_pc=0)
        chip.engine(0).start()
        chip.set_quad(True)            # the port much faster than the UART: the FIFO fills
        chip.engine(0).stream(data)
        chip.engine(0).wait_tx_empty(0.01)
        chip.port.sleep(30e-6)
        n_flow = len(mon.bytes)
        got = bytes(mon.bytes)
        # the same burst without flow control: the TX FIFO overflows
        mon.bytes.clear()
        chip.port.transact(bytes([0x80 | R.fifo(0)]) + data, 0)
        chip.engine(0).wait_tx_empty(0.01)
        chip.port.sleep(30e-6)
        return got, n_flow, len(mon.bytes)

    got, n_flow, n_raw = await sim.run_blocking(body)
    mon.stop()
    assert got == data, "with flow control: %d bytes, %s" % (n_flow, got.hex())
    assert n_raw < len(data), "without flow control nothing was lost (%d)" % n_raw
    assert mon.framing_errors == 0
    dut._log.info("64-byte burst: %d bytes out with flow control, %d without", n_flow, n_raw)


@cocotb.test()
async def drain(dut):
    """pbe_axi_host's RX drain: 200 bytes sent through the UART loopback in one flow-controlled
    burst while the peripheral drains engine 1's RX FIFO by itself (software reads nothing from
    the chip until the end); every byte arrives once, in order, none lost (no RX overflow)."""
    await start(dut)
    dut.loop01.value = 1
    img = uart_image()
    data = bytes((i * 13 + 1) & 0xFF for i in range(200))

    def body():
        chip = sim.open(dut)
        uart_setup(chip, img)
        chip.set_quad(True)
        port = chip.port
        port.set_drain(0b10)
        chip.engine(0).stream(data)
        dut._log.info("after the stream: drain level/bursts %08x, E1 status %02x, counts %s",
                      port.mmio.read32(0x38), chip.engine(1).status(), chip.counts())
        got = bytearray()
        t_end = port.now() + 0.01
        while len(got) < len(data) and port.now() < t_end:
            got += port.drain_read()
            port.sleep(20e-6)
        port.set_drain(0)
        st = chip.engine(1).status()
        return bytes(got), st, port.mmio.read32(0x38) >> 16

    got, st, bursts = await sim.run_blocking(body)
    assert got == data, "%d bytes: %s" % (len(got), got.hex())
    assert not st & R.ST_RX_OVERFLOW, hex(st)
    dut._log.info("drain: %d bytes in %d bursts", len(got), bursts)
