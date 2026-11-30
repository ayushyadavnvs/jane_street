"""The examples (host/examples) against the RTL through the sim backend, with the chip's other
engine or a Python model as the device where no hardware exists (D121):
  - spi_flash: the controller against spi_periph.pbe on engine 1 answering as a W25Q (JEDEC ID)
  - i2c and two_protocols: against a 24C02 model, with a UART monitor on pin 0
  - can: two can_node.pbe engines on a wired-AND bus (frames both ways, both records)
  - ethernet: eth_tx's TD+ wired into eth_rx (frames of 64-600 bytes, the FCS checked by the
    engine), then ARP and ping answered by the example's responder through the same loop."""
import struct

import cocotb

from pbe import Image, protocols, regs as R
from pbe.backends import sim
from helpers import I2cEeprom, UartMonitor


async def start(dut, pull=0xFF):
    sim.init_pins(dut, pull)
    await sim.wait_reset(dut)


@cocotb.test()
async def spi_flash_jedec(dut):
    from spi_flash import SpiFlash
    await start(dut)
    # controller pins 0-3 (sclk, mosi, miso, cs) to the peripheral's 4-7
    dut.jumpers.value = sim.jumpers({4: 0, 5: 1, 2: 6, 7: 3})

    def body():
        chip = sim.open(dut)
        chip.load(Image.assemble("spi_ctrl@0:0", "spi_periph@1:0"))
        protocols.spi_periph(chip, 1, 4)
        chip.engine(1).start()
        chip.engine(1).send(b"\xff\xef\x40\x18")       # the flash's answer, queued first
        f = SpiFlash(chip, engine=0, pin_base=0, sck_hz=2_000_000, load=False)
        jid = f.jedec_id()
        seen = chip.engine(1).recv(4, timeout=0.001)
        return jid, seen

    jid, seen = await sim.run_blocking(body)
    assert jid == (0xEF, 0x40, 0x18), jid
    assert seen == b"\x9f\x00\x00\x00", seen.hex()
    dut._log.info("JEDEC ID %02x %02x %02x; the emulated flash saw %s", *jid, seen.hex())


@cocotb.test()
async def i2c_eeprom(dut):
    from i2c import I2c, Eeprom24c02
    await start(dut)
    model = I2cEeprom(dut, sda=4, scl=5, addr=0x50)

    def body():
        chip = sim.open(dut)
        bus = I2c(chip, engine=1, pin_base=4, fast=True)
        found = bus.scan_range = [a for a in (0x48, 0x50, 0x51) if bus.probe(a)]
        ee = Eeprom24c02(bus)
        data = bytes([0xDE, 0xAD, 0xBE, 0xEF, 0x01, 0x23, 0x45, 0x67, 0x89, 0xAB])
        ee.write(0x0C, data)                            # crosses a page boundary at 0x10
        return found, ee.read(0x0C, len(data)), data

    found, back, data = await sim.run_blocking(body)
    model.stop()
    assert found == [0x50], found
    assert back == data, back.hex()
    assert bytes(model.mem[0x0C:0x16]) == data
    dut._log.info("24C02 model: %d STARTs, %d STOPs; write/read back ok", model.starts, model.stops)


@cocotb.test()
async def two_protocols(dut):
    import two_protocols as tp
    await start(dut)
    model = I2cEeprom(dut, sda=4, scl=5, addr=0x50)
    mon = UartMonitor(dut, 0, 115200)

    def body():
        chip = sim.open(dut)
        return tp.run(chip, rounds=2, baud=115200)

    lines = await sim.run_blocking(body)
    model.stop()
    mon.stop()
    text = bytes(mon.bytes).decode(errors="replace")
    assert all(d == b for d, b in lines), lines
    assert "round 0: wrote 00010203 read 00010203 ok" in text, text
    assert "round 1: wrote 10111213 read 10111213 ok" in text, text
    dut._log.info("UART printed while I2C ran: %r", text)


@cocotb.test()
async def can_two_nodes(dut):
    from can import CanNode
    await start(dut)
    dut.can_and.value = 1                               # TXD 0 and 4 wired-AND onto RXD 1 and 5

    def body():
        chip = sim.open(dut)
        a = CanNode(chip, engine=0, pin_base=0, bitrate=500000)
        b = CanNode(chip, engine=1, pin_base=4, bitrate=500000)
        chip.port.sleep(30e-6)                          # 11 recessive bits: bus idle
        ra, rb = [], []
        # each node's RX FIFO holds 16 bytes: read the records after every frame (a record is
        # up to 13 bytes), as can_node.pbe's host protocol asks
        for node, args in ((a, (0x123, b"\x11\x22\x33\x44")), (b, (0x7FF, b"", True)),
                           (b, (0x001, bytes(range(8))))):
            node.send(*args, timeout=1e-3)
            chip.port.sleep(5e-6)
            ra += a.receive()
            rb += b.receive()
        return ra, rb, a.counters(), b.counters()

    ra, rb, ca, cb = await sim.run_blocking(body)
    dut._log.info("node A records %s, counters %s", ra, ca)
    dut._log.info("node B records %s, counters %s", rb, cb)
    want = [(0x123, 0, 0, 0, 4, b"\x11\x22\x33\x44"), (0x7FF, 1, 0, 0, 0, b""),
            (0x001, 0, 0, 0, 8, bytes(range(8)))]
    for recs, mine in ((ra, 0), (rb, 1)):
        assert [r[:6] for r in recs] == want, recs
        for k, r in enumerate(recs):
            sent = (k == 0) == (mine == 0)
            assert r[6] & 0x02, "CRC not ok: %02x" % r[6]
            assert bool(r[6] & 0x80) == sent, "status %02x" % r[6]
            assert not r[6] & 0x10
    assert ca[0] == 0 and cb[0] == 0 and ca[2] == "error-active"


@cocotb.test()
async def ethernet_loopback(dut):
    import ethernet as E
    await start(dut, pull=0x00)
    dut.jumpers.value = sim.jumpers({2: 0})             # TD+ into RD

    def body():
        chip = sim.open(dut)
        eth = E.Eth10(chip)
        got = []
        sent = [E.test_frame(eth.mac, s, n) for s, n in enumerate((64, 600, 65))]
        for f in sent:
            eth.send(f)
        t_end = chip.port.now() + 2e-3
        while len(got) < 3 and chip.port.now() < t_end:
            got += eth.receive()
            chip.port.sleep(20e-6)
        # ARP and ping through the loop: the request comes back in, the responder answers,
        # and the answer comes back in too
        ip = bytes([192, 168, 10, 2])
        peer_mac, peer_ip = b"\x02\x00\x00\x00\x00\x99", bytes([192, 168, 10, 1])
        arp = (E.BROADCAST + peer_mac + b"\x08\x06" + b"\x00\x01\x08\x00\x06\x04\x00\x01"
               + peer_mac + peer_ip + bytes(6) + ip)
        icmp = bytearray(b"\x08\x00\x00\x00\x12\x34\x00\x01" + b"ping-payload")
        icmp[2:4] = struct.pack("!H", E.checksum(bytes(icmp)))
        iph = bytearray(b"\x45\x00" + struct.pack("!H", 20 + len(icmp)) + b"\x00\x01\x00\x00\x40\x01\x00\x00"
                        + peer_ip + ip)
        iph[10:12] = struct.pack("!H", E.checksum(bytes(iph)))
        ping = eth.mac + peer_mac + b"\x08\x00" + bytes(iph) + bytes(icmp)
        replies = []
        for req in (arp, ping):
            eth.send(req)
            t_end = chip.port.now() + 1e-3
            done = False
            while not done and chip.port.now() < t_end:
                frames = eth.receive()
                eth.serve(ip, frames)
                for f, st in frames:
                    if f[6:12] == eth.mac:              # our answer, looped back
                        replies.append((f, st))
                        done = True
                chip.port.sleep(20e-6)
        return sent, got, replies, eth.poll_tx_status()

    sent, got, replies, tx_st = await sim.run_blocking(body)
    assert len(got) == 3, got
    for s, (f, st) in zip(sent, got):
        assert st == 0x02, "status %02x" % st
        pad = s + bytes(max(0, 60 - len(s)))
        assert f == pad, (len(f), len(pad))
    assert len(replies) == 2, replies
    arp_r, st1 = replies[0]
    assert st1 == 0x02 and arp_r[12:14] == b"\x08\x06" and arp_r[20:22] == b"\x00\x02"
    assert arp_r[28:32] == bytes([192, 168, 10, 2])
    ping_r, st2 = replies[1]
    assert st2 == 0x02 and ping_r[12:14] == b"\x08\x00" and ping_r[34] == 0  # echo reply
    assert E.checksum(ping_r[14:34]) == 0
    assert all(b == 0 for b in tx_st), tx_st                # no underrun
    dut._log.info("Ethernet: 3 frames looped back with good FCS; ARP and ping answered; TX status %s",
                  bytes(tx_st).hex())


@cocotb.test()
async def can_no_ack(dut):
    """Node A alone on the bus (node B stopped): every attempt ends in an ACK error, the
    example reports the error records and TEC climbs to error-passive (ISO 11898-1: +8 per
    error, error-passive at 128; a missing ACK alone never makes a node bus-off)."""
    from can import CanNode, ST_ERROR
    await start(dut)
    dut.can_and.value = 1

    def body():
        chip = sim.open(dut)
        # 125 kbit/s: the host reads each record within 16 bit times (128 us) of its IRQ, as
        # can_node.pbe asks; at 1 Mbit/s back-to-back error frames leave 16 us
        a = CanNode(chip, engine=0, pin_base=0, bitrate=125000)
        chip.port.sleep(100e-6)
        recs = []
        try:
            a.send(0x555, b"\xaa", timeout=12e-3)
            sent = True
        except TimeoutError:
            sent = False
        recs += a.receive()
        return sent, recs, a.counters()

    sent, recs, (tec, rec, state) = await sim.run_blocking(body)
    dut._log.info("no ACK: sent=%s, TEC %d REC %d %s, %d records, last status %s", sent, tec, rec,
                  state, len(recs), hex(recs[-1][6]) if recs else None)
    assert not sent
    assert tec >= 128 and state == "error-passive", (tec, state)
    dut._log.info("statuses %s", sorted(set(hex(r[6]) for r in recs)))
    assert recs and all(r[6] & ST_ERROR for r in recs)
