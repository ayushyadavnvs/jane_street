"""Decoders that read the dumped pins back into protocol fields, for the figure labels.

They are written from the protocol specifications and read only the wires, so a label on a figure
is what the line carries, not what the testbench meant to send. Each returns fields as
(t_start_ns, t_end_ns, text, kind) for wavesvg's field rows.
"""
from wavesim import value_at, edges


# ------------------------------------------------------------------ CAN (ISO 11898-1)
def can_frame(bus, t_sof, bit_ns):
    """Decode a classic base-format data frame from its SOF falling edge. Samples each bit at
    75 % and hard/re-synchronises on every recessive-to-dominant edge. Returns (fields, bits)
    where bits = [(t_start, value, is_stuff)]."""
    falls = edges(bus, "fall", t_sof - 1, t_sof + 200 * bit_ns)
    bits = []
    t = t_sof
    run_v, run_n = None, 0
    raw = []          # destuffed bits with their start times
    stuffing = True
    need = None       # the frame length once DLC is known
    while True:
        # resync: an edge within this bit (before the sample point) moves the bit start
        for f in falls:
            if t - 0.3 * bit_ns < f < t + 0.5 * bit_ns:
                t = f
                break
        v = 1 if value_at(bus, t + 0.75 * bit_ns) == "1" else 0
        if stuffing and run_n == 5:          # a stuff bit (also after the last CRC bit)
            bits.append((t, v, True))
            run_v, run_n = v, 1
            t += bit_ns
            continue
        if need and len(raw) >= need - 10:   # CRC delimiter onwards: not stuffed
            stuffing = False
        bits.append((t, v, False))
        raw.append((t, v))
        if stuffing:
            if v == run_v:
                run_n += 1
            else:
                run_v, run_n = v, 1
        n = len(raw)
        if n == 19:
            dlc = int("".join(str(b) for _, b in raw[15:19]), 2)
            need = 19 + 8 * min(dlc, 8) + 15 + 10
        t += bit_ns
        if need and n >= need:
            break
        if n > 200:
            break
    val = lambda a, b: int("".join(str(x) for _, x in raw[a:b]), 2)
    end = lambda i: (raw[i + 1][0] if i + 1 < len(raw) else raw[i][0] + bit_ns)
    def span(a, b):  # bits a..b-1 (destuffed indexes), from the start of a to the end of b-1
        return raw[a][0], end(b - 1)
    dlc = val(15, 19)
    nd = min(dlc, 8)
    f = []
    f.append((*span(0, 1), "SOF", "sync"))
    f.append((*span(1, 12), f"ID 0x{val(1, 12):03X}", "addr"))
    f.append((*span(12, 13), "RTR", "ctl"))
    f.append((*span(13, 14), "IDE", "ctl"))
    f.append((*span(14, 15), "r0", "ctl"))
    f.append((*span(15, 19), f"DLC {dlc}", "pid"))
    for i in range(nd):
        f.append((*span(19 + 8 * i, 27 + 8 * i), f"{val(19 + 8 * i, 27 + 8 * i):02X}", "data"))
    c = 19 + 8 * nd
    f.append((*span(c, c + 15), f"CRC {val(c, c + 15):04X}", "crc"))
    f.append((*span(c + 15, c + 16), "", "ctl"))
    ack = raw[c + 16][1] if len(raw) > c + 16 else 1
    f.append((*span(c + 16, c + 17), "ACK", "ack" if ack == 0 else "nack"))
    f.append((*span(c + 17, c + 18), "", "ctl"))
    if len(raw) >= c + 25:
        f.append((*span(c + 18, c + 25), "EOF", "eop"))
    return f, bits, raw


# ------------------------------------------------------------------ USB low speed
USB_PID = {0xE1: "OUT", 0x69: "IN", 0x2D: "SETUP", 0xC3: "DATA0", 0x4B: "DATA1",
           0xD2: "ACK", 0x5A: "NAK", 0x1E: "STALL", 0xA5: "SOF"}


def usb_packets(dp, dm, t0, t1, bit_ns=666.67):
    """Low-speed packets between t0 and t1: [(t_start, t_end, fields, pid_name)]. Idle is J
    (D- high on low speed); SYNC starts at the first K; NRZI: a transition is 0, none is 1;
    a 0 is stuffed after six 1s; EOP is SE0 for two bits then J."""
    pkts = []
    t = t0
    def state(tt):
        a, b = value_at(dp, tt), value_at(dm, tt)
        if a == "0" and b == "0":
            return "SE0"
        return "J" if (a, b) == ("0", "1") else ("K" if (a, b) == ("1", "0") else "?")
    trans = sorted(set(edges(dp, "any", t0, t1) + edges(dm, "any", t0, t1)))
    i = 0
    while i < len(trans):
        ts = trans[i]
        if state(ts + 1) != "K" or state(ts - 1) != "J":
            i += 1
            continue
        # a packet: sample bits at mid-bit, resync on each transition
        bits = []          # (t_bit_start, logical bit, stuffed?)
        tb = ts
        prev = "J"
        ones = 0
        se0_at = None
        while tb < t1:
            for tr in trans:
                if tb - 0.4 * bit_ns < tr < tb + 0.4 * bit_ns:
                    tb = tr
                    break
            s = state(tb + bit_ns / 2)
            if s == "SE0":
                se0_at = tb
                break
            b = 1 if s == prev else 0
            prev = s
            if ones == 6:
                bits.append((tb, b, True))
                ones = 0
            else:
                bits.append((tb, b, False))
                ones = ones + 1 if b else 0
            tb += bit_ns
        data = [(t, b) for t, b, st in bits if not st]
        if se0_at is None or len(data) < 16:
            i += 1
            continue
        t_end = se0_at + 2 * bit_ns     # the SE0 of the EOP (then one bit of J)
        def byte(k):
            return sum(data[8 * k + j][1] << j for j in range(8))
        def tspan(a, b):  # data-bit indexes, start of a to the start of b
            ta = data[a][0]
            tz = data[b][0] if b < len(data) else se0_at
            return ta, tz
        nbytes = len(data) // 8
        pid = byte(1)
        name = USB_PID.get(pid, f"PID {pid:02X}")
        f = [(*tspan(0, 8), "SYNC", "sync"), (*tspan(8, 16), name, "pid")]
        if name in ("SETUP", "IN", "OUT", "SOF") and len(data) >= 32:
            addr = sum(data[16 + j][1] << j for j in range(7))
            endp = sum(data[23 + j][1] << j for j in range(4))
            crc5 = sum(data[27 + j][1] << j for j in range(5))
            f += [(*tspan(16, 23), f"ADDR {addr}", "addr"), (*tspan(23, 27), f"EP {endp}", "addr"),
                  (*tspan(27, 32), "CRC5", "crc")]
        elif name.startswith("DATA"):
            for k in range(2, nbytes - 2):
                f.append((*tspan(8 * k, 8 * k + 8), f"{byte(k):02X}", "data"))
            if nbytes >= 4:
                c = byte(nbytes - 2) | byte(nbytes - 1) << 8
                f.append((*tspan(8 * (nbytes - 2), 8 * nbytes), f"CRC16 {c:04X}", "crc"))
        f.append((se0_at, t_end, "EOP", "eop"))
        pkts.append((ts, t_end, f, name, bits))
        while i < len(trans) and trans[i] < t_end + 0.5 * bit_ns:
            i += 1
    return pkts


# ------------------------------------------------------------------ Manchester (10BASE-T)
def manchester_bits(tdp, t0, t1, bit_ns=100.0):
    """IEEE 802.3 Manchester on TD+: a 1 is low-then-high (rising mid-bit), a 0 high-then-low.
    Finds mid-bit transitions from the first one after t0. Returns [(t_mid, bit)]."""
    tr = edges(tdp, "any", t0, t1)
    out = []
    if not tr:
        return out
    t = tr[0]
    out.append((t, 1 if value_at(tdp, t + 1) == "1" else 0))
    for x in tr[1:]:
        if x - t > 0.75 * bit_ns:          # a mid-bit transition (the others are bit boundaries)
            if x - t > 1.5 * bit_ns:
                break
            t = x
            out.append((t, 1 if value_at(tdp, t + 1) == "1" else 0))
    return out


# ------------------------------------------------------------------ I2C
def i2c(sda, scl, t0, t1):
    """START/STOP/repeated START, bytes MSB first and ACK bits. Returns fields."""
    f = []
    ev = sorted([(t, "sda") for t in edges(sda, "any", t0, t1)] +
                [(t, "scl_r") for t in edges(scl, "rise", t0, t1)] +
                [(t, "scl_f") for t in edges(scl, "fall", t0, t1)])
    started = False
    bits = []
    byte_t0 = None
    last_fall = None
    for t, k in ev:
        if k == "sda" and value_at(scl, t) == "1" and value_at(scl, t - 1) == "1":
            if value_at(sda, t + 1) == "0":       # START or repeated START
                f.append((t - 600, t + 600, "Sr" if started else "S", "sync"))
                started = True
                bits = []
                byte_t0 = None
            else:
                f.append((t - 600, t + 600, "P", "eop"))
                started = False
        elif k == "scl_r" and started:
            if not bits:
                byte_t0 = last_fall if last_fall is not None else t - 600
            bits.append((t, 1 if value_at(sda, t + 1) == "1" else 0))
            if len(bits) == 9:
                v = sum(b << (7 - j) for j, (_, b) in enumerate(bits[:8]))
                f.append((byte_t0, bits[8][0] - 300, f"{v:02X}", "data"))
                ack = bits[8][1]
                f.append((bits[8][0] - 300, bits[8][0] + 700, "A" if ack == 0 else "N",
                          "ack" if ack == 0 else "nack"))
                bits = []
        elif k == "scl_f":
            last_fall = t
    return f


# ------------------------------------------------------------------ SPI mode 0 / generic
def spi_bytes(sclk, mosi, miso, cs, t0, t1, msb_first=True):
    """Bytes sampled on rising SCLK while CS is low: [(t_start, t_end, mosi, miso)]."""
    out = []
    rs = [t for t in edges(sclk, "rise", t0, t1) if value_at(cs, t) == "0"]
    for k in range(0, len(rs) - 7, 8):
        grp = rs[k:k + 8]
        mo = [1 if value_at(mosi, t) == "1" else 0 for t in grp]
        mi = [1 if value_at(miso, t) == "1" else 0 for t in grp]
        if not msb_first:
            mo, mi = mo[::-1], mi[::-1]
        half = (grp[-1] - grp[0]) / 14             # half an SCLK period
        a, b = grp[0] - half, grp[-1] + half
        out.append((a, b, int("".join(map(str, mo)), 2), int("".join(map(str, mi)), 2)))
    return out


# ------------------------------------------------------------------ UART (8N1, LSB first)
def uart(ch, bit_ns, t0, t1):
    """Frames on an idle-high line: [(t_start, t_end, byte)]: start bit at a falling edge, data
    sampled at mid-bit, the stop bit checked high."""
    out = []
    t_free = t0
    for f in edges(ch, "fall", t0, t1):
        if f < t_free:
            continue
        if value_at(ch, f + bit_ns / 2) != "0":
            continue
        b = sum((1 if value_at(ch, f + (1.5 + k) * bit_ns) == "1" else 0) << k for k in range(8))
        if value_at(ch, f + 9.5 * bit_ns) == "1":
            out.append((f, f + 10 * bit_ns, b))
        t_free = f + 9.5 * bit_ns
    return out
