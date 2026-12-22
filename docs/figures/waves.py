#!/usr/bin/env python3
"""Waveform figures from simulation: the real testbenches of pbe_v1/test, their pins dumped to a
VCD (wavesim.py), the fields decoded back from those pins (decode.py), drawn as SVG (wavesvg.py).

    make -C docs/figures            # every figure, then the decoder self-check (simulates what is missing)
    make -C docs/figures clean all  # simulate again from scratch
    python3 docs/figures/waves.py can usb   # some figures

Every figure comes from a bench run that passed its own checks; a failing run stops the build.
"""
import sys
from pathlib import Path

import decode
import wavesim as ws
from wavesvg import Figure, INK, MUTED, BLUE, GREEN, ORANGE, PURPLE, RED

OUT = Path(__file__).resolve().parent
CLK = 16.6672  # ns, the benches' 60 MHz clock


def save(fig, name):
    (OUT / name).write_text(fig.svg())
    print("wrote", OUT / name)


def bits_row(bits, bit_ns, stuff_text="s"):
    """[(t, value, is_stuff)] -> tick labels at mid-bit."""
    return [(t + bit_ns / 2, stuff_text if st else str(v)) for t, v, st in bits]


# ------------------------------------------------------------------ CAN
def fig_can():
    B = 96 * CLK                                  # 96 clocks a bit: 625 kbit/s
    v = ws.Vcd(ws.run("can_two"))
    bus, e0, e1 = v.sig("bus"), v.sig("e0_txd"), v.sig("e1_txd")
    # the frame where both engines start together: the 0x400 / 0x401 arbitration
    sofs, last_rec = [], None
    for t, x in bus:
        if x == "0" and last_rec is not None and t - last_rec > 10 * B:
            sofs.append(t)
        if x == "1":
            last_rec = t
    sof = next(s for s in sofs if ws.edges(e0, "fall", s - B, s + B) and ws.edges(e1, "fall", s - B, s + B))
    fields, bits, raw = decode.can_frame(bus, sof, B)
    # the first bit where engine 0 sends recessive while the bus is dominant
    lost = next(t for t, b, st in bits if ws.value_at(e0, t + 0.75 * B) == "1"
                and ws.value_at(bus, t + 0.75 * B) == "0")
    ack = next(f for f in fields if f[2] == "ACK")

    fig = Figure("CAN: engines 0 and 1 as two nodes on one bus, arbitrating (tb_can, scenario 6)")
    fig.legend = [(ORANGE, "engine 0"), (BLUE, "engine 1"), (INK, "bus (wired-AND)")]
    p = fig.panel(sof - 2 * B, sof + 17 * B, "Arbitration field, 625 kbit/s: ID 0x400 (engine 1) against 0x401 (engine 0)")
    p.digital("TXD 0", e0, ORANGE, sub="engine 0")
    p.digital("TXD 1", e1, BLUE, sub="engine 1")
    p.digital("CAN bus", bus, INK, sub="dominant = 0")
    p.ticks(bits_row(bits, B), "bit")
    p.fields([f for f in fields if f[0] < sof + 17 * B], "field")
    p.shade(lost, lost + B, "#f6e3e3")
    p.mark(lost, "engine 0 sends recessive, reads dominant: it has lost and listens from here", RED)
    p.mark(sof, "SOF: both engines start together", MUTED)
    end = ack[1] + 9 * B
    q = fig.panel(sof - 2 * B, end, "The whole frame: engine 1's frame goes out intact; engine 0, now a receiver, acknowledges it")
    q.digital("TXD 0", e0, ORANGE, sub="engine 0")
    q.digital("TXD 1", e1, BLUE, sub="engine 1")
    q.digital("CAN bus", bus, INK)
    q.fields(fields, "field")
    q.mark(ack[0], "ACK slot: engine 0 drives dominant", ORANGE)
    fig.caption = ("Field labels are decoded from the bus by docs/figures/decode.py (destuffed; 's' = stuff bit). "
                   "The bit-synchronous coder (pbe_bsync) samples every bit, compares it with what it drove, and stops "
                   "transmitting in the same bit when it loses (D66). After this frame engine 0 sends its own 0x401 frame.")
    save(fig, "wave_can_arbitration.svg")

    # ---- error frame: a disturber forces one dominant bit inside engine 0's frame
    v = ws.Vcd(ws.run("can_err"))
    bus, e0, ra, fd = v.sig("bus"), v.sig("e0_txd"), v.sig("ra_txd"), v.sig("force_dom")
    t_hit = ws.edges(fd, "rise")[0]
    sof = max(t for t in ws.edges(bus, "fall", 0, t_hit)
              if ws.value_at(bus, t - 10 * B) == "1" and not ws.edges(bus, "any", t - 10 * B, t - 1))
    fields, bits, raw = decode.can_frame(bus, sof, B)
    fields = [f for f in fields if f[1] <= t_hit + 1]
    bits = [b for b in bits if b[0] < t_hit - B / 2]
    e0_flag = ws.edges(e0, "fall", t_hit + B / 2)[0]
    ra_flag = ws.edges(ra, "fall", t_hit)[0]
    flag_end = ws.edges(bus, "rise", ra_flag)[0]
    resend = ws.edges(bus, "fall", flag_end)[0]
    fig = Figure("CAN: a bit error and the error frame that follows (tb_can, scenario 4)")
    fig.legend = [(ORANGE, "engine 0 (transmitter)"), (BLUE, "reference node A"), (RED, "disturber")]
    p = fig.panel(sof - 2 * B, resend + 14 * B, "Engine 0 sends ID 0x0FF; one recessive bit is forced dominant; both nodes signal the error; engine 0 resends")
    p.digital("TXD 0", e0, ORANGE, sub="engine 0")
    p.digital("force", fd, RED, sub="disturber")
    p.digital("TXD A", ra, BLUE, sub="ref. node A")
    p.digital("CAN bus", bus, INK)
    p.fields(fields + [(flag_end, flag_end + 8 * B, "delimiter", "eop"),
                       (flag_end + 8 * B, resend, "IFS", "idle"),
                       (resend, resend + 14 * B, "SOF, ID 0x0FF ... (resent)", "addr")], "frame")
    p.fields([(e0_flag, e0_flag + 6 * B, "error flag", "err")], "engine 0")
    p.fields([(ra_flag, ra_flag + 6 * B, "error flag", "err")], "node A")
    p.shade(t_hit, t_hit + B, "#f6e3e3")
    p.mark(t_hit, "bit error: engine 0 sent recessive and reads dominant", RED)
    p.mark(resend, "engine 0 resends", ORANGE)
    fig.caption = ("Engine 0 answers the bit error with an active error flag, six dominant bits from the next bit. "
                   "Node A, a receiver, sees six equal bits (a stuff error) and adds its own flag; "
                   "then come the 8-bit delimiter, the intermission and the resent frame. The bench checks the error "
                   "record (bit error), the resent frame at both ends, and engine 0's transmit error count: "
                   "+8 for the error, -1 for the success, 7. The disturber belongs to the bench, not the chip.")
    save(fig, "wave_can_error.svg")


# ------------------------------------------------------------------ USB low speed
def fig_usb():
    v = ws.Vcd(ws.run("usb"))
    dm, dp, oe = v.bit("bus", 0), v.bit("bus", 1), v.bit("uio_oe", 0)
    B = 40 * CLK                                   # 40 clocks a bit: 1.5 Mbit/s
    pk = decode.usb_packets(dp, dm, 0, dm[-1][0] + 1)
    i = next(k for k, p in enumerate(pk) if p[3] == "SETUP")
    setup, data0, ack = pk[i], pk[i + 1], pk[i + 2]
    j = next(k for k, p in enumerate(pk) if k > i and p[3] == "DATA1")
    seq = pk[j - 3:j + 2]                          # IN, NAK, IN, DATA1, ACK
    colors = (BLUE, ORANGE)
    fig = Figure("USB 1.1 low speed: the device answers a control transfer by itself (tb_usb)")
    fig.legend = [(BLUE, "host model drives"), (ORANGE, "chip drives (engine 0)")]

    def lanes(p, packets, turn):
        p.digital("D+", dp, driver=oe, colors=colors, sub="pin 1")
        p.digital("D-", dm, driver=oe, colors=colors, sub="pin 0")
        p.fields([f for q in packets for f in q[2]], "packet")
        for a, b in turn:
            ta = a[2][-1][1]                       # the end of the SE0 before the reply
            tb = b[0]
            p.mark(tb, f"reply {(tb - ta) / B:.1f} bit times after EOP (7.5 allowed)", ORANGE)

    p = fig.panel(setup[0] - 3 * B, ack[1] + 4 * B,
                  "SETUP stage: the host sends SETUP and DATA0 (GET_DESCRIPTOR); the engine checks both and ACKs")
    lanes(p, [setup, data0, ack], [(data0, ack)])
    q = fig.panel(seq[0][0] - 3 * B, seq[-1][1] + 4 * B,
                  "Data stage: the engine NAKs an IN until the host firmware has queued the data, then sends DATA1 itself")
    lanes(q, seq, [(seq[0], seq[1]), (seq[2], seq[3])])
    fig.caption = ("Low speed idles in J (D- high). SYNC is KJKJKJKK, bits are NRZI (a change is 0), a 0 is stuffed after six 1s, "
                   "EOP is two bit times of SE0. The line coder does the NRZI, stuffing, SE0 and CRC-16; usb_dev.pbe "
                   "(64 words) checks PID, address and CRC5 and picks ACK, NAK or the queued packet (D39-D42). "
                   "Fields decoded from the pins by decode.py.")
    save(fig, "wave_usb.svg")


# ------------------------------------------------------------------ 10BASE-T
def fig_eth():
    v = ws.Vcd(ws.run("eth"))
    tdp, tdm, rd = v.sig("tdp"), v.sig("tdm"), v.sig("rd")
    B = 100.0
    t0 = ws.edges(tdp, "rise")[0]
    bits = decode.manchester_bits(tdp, t0 - 1, t0 + 200000)
    sfd = next(k for k in range(7, len(bits)) if [b for _, b in bits[k - 7:k + 1]] == [1, 0, 1, 0, 1, 0, 1, 1])

    def byte_fields(bits, first, n, kind="data"):
        out = []
        for k in range(n):
            bb = bits[first + 8 * k:first + 8 * k + 8]
            if len(bb) < 8:
                break
            val = sum(b << j for j, (_, b) in enumerate(bb))
            out.append((bb[0][0] - B / 2, bb[-1][0] + B / 2, f"{val:02X}", kind))
        return out

    pre = [(bits[0][0] - B / 2, bits[sfd - 7][0] - B / 2, "preamble: 7 × 0x55 (1010...)", "sync"),
           (bits[sfd - 7][0] - B / 2, bits[sfd][0] + B / 2, "SFD 0xD5", "pid")]
    fig = Figure("10BASE-T Ethernet: Manchester at 10 Mbit/s, coded and recovered on chip (tb_eth)")
    fig.legend = [(ORANGE, "chip drives (engine 0)"), (BLUE, "link-partner model drives")]
    w0 = bits[sfd - 20][0] - B
    p = fig.panel(w0, bits[sfd + 1 + 48][0] + B,
                  "Transmit: the end of the preamble, the start-frame delimiter and the destination address on TD+/TD-")
    p.digital("TD+", tdp, ORANGE, sub="pin 0")
    p.digital("TD-", tdm, ORANGE, sub="pin 1")
    p.ticks([(t, str(b)) for t, b in bits if w0 <= t], "bit")
    p.fields(pre + byte_fields(bits, sfd + 1, 6), "field")
    p.mark(bits[sfd][0] + B / 2, "SFD ends: the frame starts, LSB first", MUTED)
    # the end of that frame: FCS (made by the CRC unit) and TP_IDL
    nb = len(bits)
    end = bits[-1][0] + B / 2
    idl_end = ws.edges(tdp, "fall", end + 10)[0]
    q = fig.panel(bits[nb - 8 * 6][0] - B, idl_end + 600,
                  "Transmit, end of the 64-byte frame: the FCS from the CRC-32 unit, then TP_IDL")
    q.digital("TD+", tdp, ORANGE)
    q.digital("TD-", tdm, ORANGE)
    q.fields(byte_fields(bits, nb - 48, 2) + byte_fields(bits, nb - 32, 4, "crc")
             + [(end, idl_end, "TP_IDL", "eop")], "field")
    q.mark(idl_end, f"TP_IDL: {idl_end - end:.0f} ns high, then the driver idles", MUTED)
    q.mark(bits[nb - 32][0] - B / 2, "FCS: 4 bytes from the CRC-32 unit", ORANGE)
    # receive: the model's frame on RD and the bytes engine 1 pushes into its RX FIFO
    push, din = v.bit("dut.rx_push", 1), v.field("dut.rx_din", 8, 8)
    r0 = next(t for t in ws.edges(rd, "rise") if t > 1.5e6)
    rb = decode.manchester_bits(rd, r0 - 1, r0 + 200000)
    rs = next(k for k in range(7, len(rb)) if [b for _, b in rb[k - 7:k + 1]] == [1, 0, 1, 0, 1, 0, 1, 1])
    wr0, wr1 = rb[rs - 12][0] - B, rb[rs + 1 + 64][0] + B
    pushes = [(t, f"{ws.value_at(din, t + 1):02X}") for t in ws.edges(push, "rise", wr0, wr1)]
    r = fig.panel(wr0, wr1, "Receive: the link partner's frame on RD; engine 1 pushes each recovered byte into its RX FIFO")
    r.digital("RD", rd, BLUE, sub="pin 2")
    r.fields([(rb[rs - 12][0] - B / 2, rb[rs - 7][0] - B / 2, "preamble", "sync"),
              (rb[rs - 7][0] - B / 2, rb[rs][0] + B / 2, "SFD", "pid")] + byte_fields(rb, rs + 1, 8), "on the wire")
    r.ticks(pushes, "RX FIFO", color=GREEN)
    r.mark(pushes[0][0], f"first byte in the FIFO {pushes[0][0] - (rb[rs + 8][0] + B / 2):.0f} ns after its last bit", GREEN)
    fig.caption = ("Manchester: a 1 is low-then-high at mid-bit, a 0 high-then-low; 60 MHz makes a half bit exactly 3 clocks (D92). "
                   "The line coder recovers the clock from the mid-bit transitions, hunts for the SFD and feeds the CRC unit; "
                   "eth_rx.pbe (17 words) only moves bytes (D93, D101). Bits and bytes decoded from the pins by decode.py; "
                   "the RX FIFO row is the engine's own push.")
    save(fig, "wave_ethernet.svg")


# ------------------------------------------------------------------ DShot600 (blind benchmark)
def fig_dshot():
    v = ws.Vcd(ws.run("dshot"))
    d = v.sig("d")
    B = 1666.7
    rises = ws.edges(d, "rise")
    starts = [t for k, t in enumerate(rises) if k == 0 or t - rises[k - 1] > 5000]
    # the frame with throttle 1046 (the third the bench sends)
    for s in starts:
        rs = [t for t in rises if s <= t < s + 16.5 * B]
        bits = []
        for t in rs:
            f = ws.edges(d, "fall", t, t + B)[0]
            bits.append((t, 1 if f - t > 937.5 else 0, f - t))
        val = sum(b << (15 - k) for k, (_, b, _) in enumerate(bits))
        if len(bits) == 16 and val >> 5 == 1046:
            break
    thr, tlm, crc = val >> 5, (val >> 4) & 1, val & 15
    fig = Figure("DShot600, from the blind benchmark: one frame, throttle 1046 (tb_dshot)")
    fig.legend = [(ORANGE, "chip drives (engine 0)")]
    p = fig.panel(s - B, s + 17 * B, "16 bits at 600 kbit/s, MSB first: a 0 is high for 625 ns, a 1 for 1250 ns, in a 1.667 µs bit")
    p.digital("D", d, ORANGE, sub="pin 0")
    p.ticks([(t + B / 2, str(b)) for t, b, _ in bits], "bit")
    p.ticks([(t + h / 2, f"{h:.0f}") for t, b, h in bits], "high (ns)", color=MUTED)
    p.fields([(bits[0][0], bits[11][0], f"throttle {thr}", "data"),
              (bits[11][0], bits[12][0], "T", "ctl"),
              (bits[12][0], bits[15][0] + B, f"check {crc:X}", "crc")], "field")
    fig.caption = ("The checksum (v ^ v>>4 ^ v>>8) & 0xF of the 12 data bits comes from the CRC unit configured as x^4 + 1 "
                   "(D112); dshot600.pbe is 64 words, written in the benchmark with src/ unchanged. "
                   "The bench's decoder measures every period (within 1 %) and every high time (within 60 ns). "
                   "Bits decoded from the pin by this script.")
    save(fig, "wave_dshot.svg")


# ------------------------------------------------------------------ I2C, SPI, and UART + I2C at once (tb_pbe)
def fig_i2c_spi():
    v = ws.Vcd(ws.run("pbe"))
    pin = lambda k: v.bit("bus", k)
    oe = lambda k: v.bit("uio_oe", k)
    sda, scl = pin(4), pin(5)
    t_end = v.ch["bus"][-1][0]
    f = decode.i2c(sda, scl, 0, t_end)
    starts = [x for x in f if x[2] in ("S", "Sr")]
    stops = [x for x in f if x[2] == "P"]
    w0, w1 = starts[0][0], stops[0][1]                  # the write: S A0 10 DE AD P
    r0, r1 = starts[1][0], stops[1][1]                  # the read: S A0 10 Sr A1 .. P
    fig = Figure("The baseline protocols: I2C write and read, and SPI (tb_pbe, tests 2 and 3)")
    fig.legend = [(ORANGE, "chip drives (low, open-drain for I2C)"), (BLUE, "released / the device drives")]
    def i2c_panel(a, b, heading):
        p = fig.panel(a - 4000, b + 4000, heading)
        p.digital("SCL", scl, driver=oe(5), colors=(BLUE, ORANGE), sub="pin 5")
        p.digital("SDA", sda, driver=oe(4), colors=(BLUE, ORANGE), sub="pin 4")
        inside = [x for x in f if a - 1000 <= x[0] <= b]
        p.fields([x for x in inside if x[3] == "data"], "byte")
        p.ticks([((x[0] + x[1]) / 2, "ACK" if x[2] == "A" else "NACK") for x in inside if x[3] in ("ack", "nack")],
                "ACK bit", color=GREEN)
        for x in inside:
            if x[2] in ("S", "Sr", "P"):
                t = (x[0] + x[1]) / 2
                p.mark(t, {"S": "START", "Sr": "repeated START", "P": "STOP"}[x[2]], PURPLE)
        return p
    p = i2c_panel(w0, w1, "I2C write at fast-mode timing: address 0x50 + W, register 0x10, data 0xDE 0xAD")
    i2c_panel(r0, r1, "I2C read: register pointer 0x10, repeated START, address 0x50 + R, two bytes, NACK, STOP")
    sclk, mosi, miso, cs = pin(0), pin(1), pin(2), pin(3)
    falls = ws.edges(cs, "fall")
    s0 = falls[0]
    s1 = ws.edges(cs, "rise", falls[-1])[0]
    by = decode.spi_bytes(sclk, mosi, miso, cs, s0 - 1, s1 + 1)
    q = fig.panel(s0 - 1500, s1 + 1500, "SPI controller, mode 0 (spi_ctrl.pbe, 16 words): three bytes, full duplex")
    q.digital("CS_n", cs, ORANGE, sub="pin 3")
    q.digital("SCLK", sclk, ORANGE, sub="pin 0")
    q.digital("MOSI", mosi, ORANGE, sub="pin 1")
    q.digital("MISO", miso, BLUE, sub="pin 2, device")
    q.fields([(a, b, f"{mo:02X}", "data") for a, b, mo, mi in by], "MOSI byte")
    q.fields([(a, b, f"{mi:02X}", "addr") for a, b, mo, mi in by], "MISO byte")
    fig.caption = ("I2C (i2c_ctrl.pbe, 34 words, engine 1): between bytes the engine holds SCL low until the host queues "
                   "the next byte, which I2C allows; the bench checks UM10204 fast-mode timing and clock stretching. "
                   "SPI (spi_ctrl.pbe, engine 0): CS_n rises between bytes here because the bench queues one byte at a "
                   "time. START/STOP, ACK bits and bytes are decoded from the pins by decode.py.")
    save(fig, "wave_i2c_spi.svg")

    # ---- UART on engine 0 while engine 1 runs I2C (test 3)
    u = pin(0)
    bit = 100 * CLK
    frames = decode.uart(u, bit, w0 - 100000, w1)
    a = min(frames[0][0], w0) - 3000
    b = max(frames[-1][1], w0) + 25000
    fig = Figure("Two protocols at once: UART on engine 0 and I2C on engine 1 (tb_pbe, test 3)")
    fig.legend = [(ORANGE, "chip drives"), (BLUE, "released / the device drives")]
    p = fig.panel(a, b, "Engine 0 sends four UART bytes (600 kbaud) while engine 1 starts an I2C write")
    p.digital("UART TX", u, ORANGE, sub="engine 0, pin 0")
    p.fields([(x, y, f"{c:02X}", "data") for x, y, c in frames], "UART byte")
    p.digital("SCL", scl, driver=oe(5), colors=(BLUE, ORANGE), sub="engine 1, pin 5")
    p.digital("SDA", sda, driver=oe(4), colors=(BLUE, ORANGE), sub="engine 1, pin 4")
    p.fields([x for x in f if a <= x[0] <= b and x[3] == "data"], "I2C byte")
    st = next(x for x in f if x[2] == "S" and a <= x[0] <= b)
    p.mark((st[0] + st[1]) / 2, "I2C START: the UART is still sending", PURPLE)
    fig.caption = ("The programs (uart_tx.pbe, 8 words; i2c_ctrl.pbe, 34 words) are unchanged and know nothing of each other: "
                   "PIN_BASE puts I2C on pins 4-5 and PIN_OWN gives those pins to engine 1. The bench checks every UART byte "
                   "and every I2C transaction of the test, with the I2C timing, while both run.")
    save(fig, "wave_concurrent.svg")


# ------------------------------------------------------------------ decoder self-check
def check():
    """The decoders against values the benches themselves send (`python3 waves.py --check`):
    a figure label is only trusted if its decoder reads these back exactly."""
    bad = []
    def expect(what, got, want):
        print(f"  {'ok ' if got == want else 'BAD'} {what}: {got}")
        if got != want:
            bad.append(what)
    B = 96 * CLK
    v = ws.Vcd(ws.run("can_two"))
    bus = v.sig("bus")
    sofs, last = [], None
    for t, x in bus:
        if x == "0" and last is not None and t - last > 10 * B:
            sofs.append(t)
        if x == "1":
            last = t
    got = []
    for s in sofs:
        f, _, _ = decode.can_frame(bus, s, B)
        got.append(tuple(x[2] for x in f if x[2].startswith(("ID ", "DLC")))
                   + tuple(x[3] for x in f if x[2] == "ACK"))
    # tb_can scenario 6 sends 0x111 (DLC 5), 0x222 (remote, DLC 0), B's 0x010 (DLC 8), 0x400 (DLC 2), 0x401 (DLC 1)
    expect("CAN frames: ID, DLC and a dominant ACK slot", got,
           [("ID 0x111", "DLC 5", "ack"), ("ID 0x222", "DLC 0", "ack"), ("ID 0x010", "DLC 8", "ack"),
            ("ID 0x400", "DLC 2", "ack"), ("ID 0x401", "DLC 1", "ack")])
    v = ws.Vcd(ws.run("usb"))
    dm, dp = v.bit("bus", 0), v.bit("bus", 1)
    pk = decode.usb_packets(dp, dm, 0, dm[-1][0] + 1)
    after_setup = [pk[k + 1][3] for k in range(len(pk) - 1) if pk[k][3] == "SETUP"]
    expect("USB: every SETUP token is followed by a DATA0 packet", sorted(set(after_setup)), ["DATA0"])
    first = next(k for k in range(len(pk)) if pk[k][3] == "SETUP")
    expect("USB: the first request (tb_usb's GET_DESCRIPTOR)",
           [x[2] for x in pk[first + 1][2] if x[3] == "data"], ["80", "06", "00", "01", "00", "00", "40", "00"])
    v = ws.Vcd(ws.run("pbe"))
    f = decode.i2c(v.bit("bus", 4), v.bit("bus", 5), 0, v.ch["bus"][-1][0])
    expect("I2C: test 3's first two transactions", " ".join(x[2] for x in f[:23]),
           "S A0 A 10 A DE A AD A P S A0 A 10 A Sr A1 A DE A AD N P")
    if bad:
        raise SystemExit(f"decoder check failed: {bad}")
    print("decoder check passed")


FIGS = {"can": fig_can, "usb": fig_usb, "eth": fig_eth, "dshot": fig_dshot, "i2c": fig_i2c_spi}


def main(argv):
    if argv == ["--check"]:
        return check()
    names = argv or list(FIGS)
    for n in names:
        FIGS[n]()


if __name__ == "__main__":
    main(sys.argv[1:])
