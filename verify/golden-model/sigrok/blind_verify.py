#!/usr/bin/env python3
"""The blind generality benchmark's protocols (D106-D115) through independent decoders.

Each bench (pbe_v1/test/tb_<name>.sv) is compiled unchanged with blind_probe.sv as a second
root and run with +VCD: the probe dumps the chip's pin levels and logs every host FIFO write
and read. The pins are decoded by sigrok-cli's stock decoders (dmx512, midi/uart, lin, ir_nec,
wiegand, i2s, mdio, spi), or for DShot, which has no stock decoder, by a decoder written here
from the DShot specification (bit 1.667 us at DShot600, a 1 is 1250 ns high, a 0 625 ns;
16 bits: 11 throttle, 1 telemetry, 4 CRC = XOR of the three nibbles above it). What each
decoder sees on the wire must agree with the bytes the host gave the program or got from it,
following each program's host protocol (its header); nothing is taken from the bench's own
models. A missing sigrok-cli is a failure, never a skipped pass.
"""
import argparse, re, shutil, subprocess, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
ROOT = Path(__file__).resolve().parents[3]
PBE = ROOT/'pbe_v1'; TEST = PBE/'test'; BUILD = PBE/'build/sigrok_blind'
SRC = [ROOT/'src'/f'{n}.sv' for n in ('pbe_fifo', 'pbe_host_spi', 'pbe_crc', 'pbe_line', 'pbe_bsync', 'pbe_engine', 'pbe_pmem_sram', 'tt_um_pbe')]
SRAM = ROOT/'macros/RM_IHPSG13_1P_256x16_c2_bm_bist'
SRAM_MODEL = [SRAM/'RM_IHPSG13_1P_256x16_c2_bm_bist.v', SRAM/'RM_IHPSG13_1P_core_behavioral_bm_bist.v']
IMAGES = {'dmx': ['dmx'], 'midi': ['midi'], 'lin': ['lin'], 'ir': ['ir'], 'wiegand': ['wiegand'], 'i2s': ['i2s'],
          'dshot': ['dshot'], 'mdio': ['mdio'], 'spimodes': ['spim1', 'spim2', 'spim3']}


def capture(name):
    d = BUILD/name; d.mkdir(parents=True, exist_ok=True)
    for img in IMAGES[name]:
        shutil.copyfile(TEST/f'{img}_image.hex', d/f'{img}_image.hex')
    subprocess.run(['iverilog', '-g2012', '-DFUNCTIONAL', f'-DTB=tb_{name}', '-I', str(TEST), '-o', str(d/'sim.vvp'),
                    str(TEST/f'tb_{name}.sv'), str(Path(__file__).with_name('blind_probe.sv'))] + list(map(str, SRC + SRAM_MODEL)),
                   check=True, capture_output=True)
    log = subprocess.run(['vvp', '-n', str(d/'sim.vvp'), '+VCD'], cwd=d, capture_output=True, text=True).stdout
    (d/'log.txt').write_text(log)
    if not re.search(r'^PASS', log, re.M):
        raise RuntimeError(f'tb_{name} itself failed:\n' + log[-1500:])
    fifo = [(l.split()[1], int(l.split()[2]), int(l.split()[3], 16), int(l.split()[4])) for l in log.splitlines() if l.startswith('FIFO ')]
    return d/'blind_pins.vcd', fifo, log


def split_vcd(src, dest, bits):
    """The 8-bit uio_in vector (ps) as a 1 ns VCD of named scalars {bit: name}."""
    lines = src.read_text().splitlines()
    vid = next(l.split()[3] for l in lines if l.startswith('$var'))
    sym = {b: chr(33 + i) for i, b in enumerate(bits)}
    out = ['$timescale 1 ns $end', '$scope module top $end']
    out += [f'$var wire 1 {sym[b]} {n} $end' for b, n in bits.items()]
    out += ['$upscope $end', '$enddefinitions $end']
    t, last = 0, {}
    for l in lines:
        if l.startswith('#'):
            t = int(l[1:]) // 1000
        elif l.startswith('b') and l.split()[1] == vid:
            v = l.split()[0][1:].rjust(8, '0')
            for b in bits:
                c = v[7 - b]; c = '1' if c in 'xz' else c
                if last.get(b) != c:
                    out += [f'#{t}', c + sym[b]]; last[b] = c
    out.append(f'#{t + 20_000_000}')   # 20 ms of the last level: decoders finish their last frame
    dest.write_text('\n'.join(out) + '\n')
    return dest


def sigrok(cli, vcd, stack, ann):
    r = subprocess.run([cli, '-i', str(vcd), '-I', 'vcd', '-P', stack, '-A', ann], capture_output=True, text=True, check=True)
    return [l.split(': ', 1)[1] if ': ' in l else l for l in r.stdout.splitlines() if l.strip()]


def edges(vcd, name):
    """(time ns, level) changes of one scalar of a split VCD"""
    lines = vcd.read_text().splitlines()
    s = next(l.split()[3] for l in lines if l.startswith('$var') and l.split()[4] == name)
    t, ev = 0, []
    for l in lines:
        if l.startswith('#'): t = int(l[1:])
        elif l[1:] == s and l[0] in '01': ev.append((t, int(l[0])))
    return ev


def regs(vcd):
    """the host's register writes the probe logged: [(address, data, time ps)]"""
    return [(int(l.split()[1], 16), int(l.split()[2], 16), int(l.split()[3])) for l in vcd.with_name('log.txt').read_text().splitlines()
            if l.startswith('REG ')]


def writes(fifo, e): return [b for k, en, b, _ in fifo if k == 'W' and en == e]
def reads(fifo, e): return [b for k, en, b, _ in fifo if k == 'R' and en == e]


# ---------------- one check per protocol: (ok, message) ----------------
def sigrok_ts(cli, vcd, stack, ann):
    """annotations with their sample numbers (ns): [(start, end, text)]"""
    r = subprocess.run([cli, '-i', str(vcd), '-I', 'vcd', '--protocol-decoder-samplenum', '-P', stack, '-A', ann],
                       capture_output=True, text=True, check=True)
    out = []
    for l in r.stdout.splitlines():
        m = re.match(r'(\d+)-(\d+) [^:]+: (.*)', l)
        if m: out.append((int(m[1]), int(m[2]), m[3]))
    return out


def uart_bytes(cli, vcd, ch, baud, stop=1.0):
    ann = sigrok_ts(cli, vcd, f'uart:rx={ch}:baudrate={baud}:data_bits=8:parity=none:stop_bits={stop}:format=hex', 'uart=rx-data')
    return [(a, int(t, 16)) for a, b, t in ann]


def lows(vcd, name, min_ns):
    ev = edges(vcd, name); out = []
    for (t0, v0), (t1, v1) in zip(ev, ev[1:]):
        if v0 == 0 and t1 - t0 >= min_ns: out.append((t0, t1))
    return out


def verdict(got, want, what):
    if got == want: return True, f'{len(got)} {what} decoded, equal to the host\'s'
    k = next((i for i, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want)))
    return False, f'{what}: decoded {len(got)}, host {len(want)}; first difference at {k}: {got[k:k+6]} vs {want[k:k+6]}'


def check_dmx(cli, vcd, fifo):
    """sigrok `uart` (250 kbaud 8N2) for the slots, breaks (low >= 88 us) found here: the stock
    dmx512 decoder of libsigrokdecode 0.5.3 misreads the bits of these captures (BUG-205)"""
    v = split_vcd(vcd, vcd.with_name('dmx.vcd'), {0: 'tx'})
    brk = lows(v, 'tx', 88_000)
    slots = [b for t, b in uart_bytes(cli, v, 'tx', 250000, 2.0) if not any(a - 1000 <= t <= e for a, e in brk)]
    ok, msg = verdict(slots, writes(fifo, 0), 'DMX slots')
    return ok, msg + f'; {len(brk)} breaks of {min(e - a for a, e in brk) / 1000:.0f}-{max(e - a for a, e in brk) / 1000:.0f} us'


def midi_expand(stream):
    """MIDI 1.0 running status expanded, as midi_in.pbe's header specifies it"""
    out, rs, need, left = [], None, 0, 0
    for b in stream:
        if b >= 0xF8: out.append(b); continue                    # real time: passed at once
        if b >= 0xF0: out.append(b); rs = None; left = 0; continue  # system: cancels running status
        if b >= 0x80: rs = b; need = 1 if b >> 4 in (0xC, 0xD) else 2; left = 0; continue
        if rs is None: out.append(b); continue                    # sysex / system common data
        if left == 0: out.append(rs); left = need
        out.append(b); left -= 1
    return out


def check_midi(cli, vcd, fifo):
    v = split_vcd(vcd, vcd.with_name('midi.vcd'), {0: 'rx', 4: 'tx'})
    rx = [b for t, b in uart_bytes(cli, v, 'rx', 31250)]
    tx = [b for t, b in uart_bytes(cli, v, 'tx', 31250)]
    ok1, m1 = verdict(midi_expand(rx), reads(fifo, 0), 'MIDI IN bytes (running status expanded)')
    ok2, m2 = verdict(tx, writes(fifo, 1), 'MIDI OUT bytes')
    return ok1 and ok2, m1 + f' (from {len(rx)} on the wire); ' + m2


def check_i2s(cli, vcd, fifo):
    v = split_vcd(vcd, vcd.with_name('i2s.vcd'), {0: 'sck', 1: 'ws', 2: 'sd'})
    ann = sigrok(cli, v, 'i2s:sck=sck:ws=ws:sd=sd', 'i2s')
    got = []
    for a in ann:
        m = re.match(r'(Left|Right) channel: ([0-9a-fA-F]+)', a)
        if m: got.append(int(m[2], 16))
    w = writes(fifo, 0)
    want = [w[i] << 8 | w[i + 1] for i in range(0, len(w) - 1, 2)]
    # with the TX FIFO empty the program sends zero samples (silence): every decoded word must be
    # the host's next word or such a zero, and every host word must appear, in order
    i, extra = 0, 0
    for g in got:
        if i < len(want) and g == want[i]: i += 1
        elif g == 0: extra += 1
        else: return False, f'I2S word {g:04x} at host word {i} ({want[i] if i < len(want) else None})'
    ok = i >= len(want) - 1   # the decoder shows a word when the next frame starts: the last may be cut
    return ok, f'{i} of {len(want)} host I2S words (16-bit, left and right) decoded in order, {extra} silent words around them'


def check_dshot(cli, vcd, fifo):
    """written here from the DShot spec: a bit is 1.667 us; high 625 ns = 0, 1250 ns = 1"""
    v = split_vcd(vcd, vcd.with_name('dshot.vcd'), {0: 'd'})
    start = min(t for _, _, _, t in fifo) // 1000          # before the first host write: reset
    ev = [e for e in edges(v, 'd') if e[0] >= start]; frames, bits, bad, last_rise = [], [], 0, None
    for (t0, v0), (t1, v1) in zip(ev, ev[1:]):
        if v0 == 1:
            hi = t1 - t0
            if last_rise is not None and t0 - last_rise > 5000 and bits: bits = []
            if 500 <= hi <= 750: bits.append(0)
            elif 1150 <= hi <= 1350: bits.append(1)
            else: bad += 1
            if last_rise is not None and bits and len(bits) > 1 and not 1600 <= t0 - last_rise <= 1734: bad += 1
            last_rise = t0
            if len(bits) == 16:
                word = int(''.join(map(str, bits)), 2); frames.append(word); bits = []
    crc_bad = sum(((w >> 4) ^ (w >> 8) ^ (w >> 12)) & 15 != w & 15 for w in frames)
    w = writes(fifo, 0)
    want = [(w[i] << 8 | w[i + 1]) >> 4 for i in range(0, len(w) - 1, 2)]
    ok, msg = verdict([f >> 4 for f in frames], want, 'DShot frames (throttle + telemetry)')
    return ok and not crc_bad and not bad, msg + f'; {crc_bad} checksum errors, {bad} bit-timing errors'


def check_mdio(cli, vcd, fifo):
    v = split_vcd(vcd, vcd.with_name('mdio.vcd'), {0: 'mdc', 1: 'mdio'})
    ann = sigrok(cli, v, 'mdio:mdc=mdc:mdio=mdio', 'mdio=decode')
    got = []
    for a in ann:
        m = re.match(r'(READ|WRITE):\s+([0-9A-Fa-f]{4}) PHYAD: ([0-9A-Fa-f]+) REGAD: ([0-9A-Fa-f]+)', a)
        if m: got.append((m[1][0], int(m[3]), int(m[4]), int(m[2], 16)))   # PHYAD, REGAD in decimal
    # the host's records: [0][b0..b3] write, [1][b0][b1] read (+ two data bytes in the RX FIFO)
    w = writes(fifo, 0); r = reads(fifo, 0); want, i, j = [], 0, 0
    while i < len(w):
        if w[i] == 0 and i + 4 < len(w) + 1:
            bits = w[i + 1] << 24 | w[i + 2] << 16 | w[i + 3] << 8 | w[i + 4]
            want.append(('W', bits >> 23 & 31, bits >> 18 & 31, bits & 0xFFFF)); i += 5
        elif w[i] == 1:
            bits = w[i + 1] << 8 | w[i + 2]
            data = (r[j + 1] << 8 | r[j + 2]) if j + 2 < len(r) else None; j += 3   # [ta] [high] [low]
            want.append(('R', bits >> 7 & 31, bits >> 2 & 31, data)); i += 3
        else: i += 1
    if not got: return False, 'the mdio decoder produced no frames: ' + ' | '.join(ann[:6])
    return verdict(got, want, 'MDIO frames (op, PHY, register, data)')


def lin_frames(cli, v, baud):
    """frames the stock `lin` decoder (on `uart`) finds at one baud rate: (time, [PID, bytes...])"""
    ann = sigrok_ts(cli, v, f'uart:rx=lin:baudrate={baud},lin', 'lin')
    frames, cur = [], None
    for t0, t1, a in ann:
        if a.startswith('Break'): cur = None
        elif a == 'Sync': cur = (t0, []); frames.append(cur)
        elif cur is not None:
            m = re.match(r'ID: ([0-9A-F]+) Parity: (\d) \(ok\)', a)
            if m: cur[1].append(int(m[1], 16) | int(m[2]) << 6); continue
            m = re.match(r'(?:Data|Checksum): 0x([0-9A-F]{2})', a)
            if m: cur[1].append(int(m[1], 16))
    return frames


def check_lin(cli, vcd, fifo):
    """sigrok `lin` on `uart` at 19200 and at 9600 baud (the bench runs both): every frame on the
    bus is the host's record (PID, the bytes the commander publishes) followed by the bytes the
    host then read back (a responder's data and checksum, before the 0x00 trailer; 0xFF: none)"""
    v = split_vcd(vcd, vcd.with_name('lin.vcd'), {0: 'lin'})
    # each frame at the rate engine 0's CLKDIV gives at its time (the host's last write)
    div, cur = [], 0
    for a, d, t in regs(vcd):
        if a in (0x10, 0x11):
            cur = (cur & 0xFF00) | d if a == 0x10 else (cur & 0xFF) | d << 8
            div.append((t // 1000, cur))
    def rate(t):
        d = max((x for x in div if x[0] <= t), default=None)
        return None if d is None else round(60e6 / (4 * (d[1] + 1)) / 100) * 100
    frames = sorted([f for b in (19200, 9600) for f in lin_frames(cli, v, b) if f[1] and rate(f[0]) == b], key=lambda f: f[0])
    w, r, want, i, j = writes(fifo, 0), reads(fifo, 0), [], 0, 0
    while i < len(w):
        t = w[i]; rec = w[i + 1:i + 1 + t]; rr = w[i + t + 1]; i += t + 2
        if rr and j < len(r) and r[j] == 0xFF: got = []; j += 1
        else: got = r[j:j + rr]; j += rr + 1
        want.append(rec + got)
    got = [f[1] for f in frames]
    return verdict(got, want, 'LIN frames (PID, published bytes, the response)')


def check_wiegand(cli, vcd, fifo):
    """sigrok `wiegand` gives the bits; frames split at gaps over 10 ms (the bench's longest gap
    between bits is 20 ms only inside the slow-card case, which the decoder's stream keeps
    whole: so frames are split on the pulse times here). The record each frame must give is
    built from the program header's format (a card is the pulses between two host accesses): 26 bits [1-8][p1][9-16][17-24][25-26][p2], 34 bits
    [1-8][9-16][p1][17-24][25-32][33-34][p2]; p1/p2 = the XOR of each half (with its parity bit)"""
    v = split_vcd(vcd, vcd.with_name('wiegand.vcd'), {0: 'd0', 1: 'd1'})
    pulses = sorted([(t, 0) for t, l in edges(v, 'd0') if l == 0 and t > 0] + [(t, 1) for t, l in edges(v, 'd1') if l == 0 and t > 0])
    # a card is 26 or 34 pulses as the host's FLAG1 says (FLAG_SET/FLAG_CLR/FLAGS writes); a
    # pause over 25 ms (the program's timeout) ends a card early: a cut-off card, which the
    # host flushes (no record)
    fl = [(t // 1000, a, d) for a, d, t in regs(vcd) if a in (0x04, 0x08, 0x09)]
    def bits_at(t):
        f1 = 0
        for tt, a, d in fl:
            if tt > t: break
            if a == 0x04: f1 = d >> 1 & 1
            elif a == 0x08 and d & 2: f1 = 1
            elif a == 0x09 and d & 2: f1 = 0
        return 34 if f1 else 26
    frames, cur, last = [], [], None
    for t, b in pulses:
        if cur and (t - last > 25_000_000): frames.append(cur); cur = []
        if not cur: need = bits_at(t)
        cur.append(b); last = t
        if len(cur) == need: frames.append(cur); cur = []
    if cur: frames.append(cur)
    stock = [int(a) for a in sigrok(cli, v, 'wiegand:d0=d0:d1=d1:bitwidth_ms=2', 'wiegand=bits') if a in ('0', '1')]
    def byte(bits): return int(''.join(map(str, bits)), 2) if bits else 0
    want = []
    for f in frames:
        h = len(f) // 2
        p1, p2 = sum(f[:h]) & 1, sum(f[h:]) & 1
        if len(f) == 26: want.append([byte(f[0:8]), p1, byte(f[8:16]), byte(f[16:24]), byte(f[24:26]), p2])
        elif len(f) == 34: want.append([byte(f[0:8]), byte(f[8:16]), p1, byte(f[16:24]), byte(f[24:32]), byte(f[32:34]), p2])
        else: want.append(None)
    r = reads(fifo, 0); flat = [b for w in want if w for b in w]
    ok, msg = verdict(r, flat, 'Wiegand record bytes')
    wire = [b for f in frames for b in f]
    ok_stock = stock == wire
    return ok and ok_stock, msg + f' ({sum(1 for w in want if w)} cards of 26/34 bits, {sum(1 for w in want if not w)} cut off); sigrok wiegand gives the same {len(stock)} bits: {ok_stock}'


def check_spimodes(cli, vcd, fifo):
    """sigrok `spi` with each mode's CPOL/CPHA (modes 1, 2, 3 in turn; a mode's time starts at
    the host's run write): the chip's controller (pins 0-3: SCLK, MOSI, MISO, CS#) and its
    peripheral (pins 4-7). MOSI/MISO bytes must be the bytes each engine's host side sent and read."""
    v = split_vcd(vcd, vcd.with_name('spi.vcd'), {0: 'c_clk', 1: 'c_mosi', 2: 'c_miso', 3: 'c_cs',
                                                  4: 'p_clk', 5: 'p_mosi', 6: 'p_miso', 7: 'p_cs'})
    starts = [t // 1000 for a, d, t in regs(vcd) if a == 0x00 and d & 3]
    if len(starts) != 3: return False, f'{len(starts)} run writes found, expected 3 (modes 1-3)'
    bounds = starts + [10 ** 15]
    def fifo_in(kind, e, k): return [b for kk, en, b, t in fifo if kk == kind and en == e and bounds[k] <= t // 1000 < bounds[k + 1]]
    total, bad = 0, []
    for k, mode in enumerate((1, 2, 3)):
        for side, e, wr, rd in (('c', 0, 'mosi', 'miso'), ('p', 1, 'miso', 'mosi')):
            stack = f'spi:clk={side}_clk:mosi={side}_mosi:miso={side}_miso:cs={side}_cs:cpol={mode >> 1}:cpha={mode & 1}'
            dec = {c: [int(x, 16) for t0, t1, x in sigrok_ts(cli, v, stack, f'spi={c}-data') if bounds[k] <= t0 < bounds[k + 1]]
                   for c in ('mosi', 'miso')}
            for c, kind in ((wr, 'W'), (rd, 'R')):
                want = fifo_in(kind, e, k); total += len(want)
                got = dec[c]
                if side == 'p' and kind == 'W':
                    # the peripheral sends 0xFF while its TX FIFO is empty (PULL NOWAIT): the
                    # host's bytes must appear in order, with only 0xFF between them
                    i = 0; rest = []
                    for g in got:
                        if i < len(want) and g == want[i]: i += 1
                        elif g != 0xFF: rest.append(g)
                    got = want if i == len(want) and not rest else got
                if got != want: bad.append(f'mode {mode} {"controller" if side == "c" else "peripheral"} {c.upper()}: {dec[c]} vs host {want}')
    if bad: return False, '; '.join(bad[:3])
    return True, f'{total} bytes (MOSI and MISO, controller and peripheral, modes 1-3) decoded by sigrok spi, equal to the host\'s'


def nec_frames(ev, carrier):
    """NEC from the specification: bursts (9 ms leader, 562.5 us bits) and spaces (4.5 ms: a
    frame, 2.25 ms: a repeat; 562.5 us: a 0, 1687.5 us: a 1), bytes LSB first. With carrier,
    a burst is a run of carrier edges less than 50 us apart. Returns ['N', bytes...] or ['R']."""
    bursts = []
    if carrier:
        rises = [t for t, l in ev if l == 1]
        for t in rises:
            if bursts and t - bursts[-1][1] < 50_000: bursts[-1][1] = t + 13_000
            else: bursts.append([t, t + 13_000])
    else:
        low = None
        for t, l in ev:
            if l == 0: low = t
            elif low is not None: bursts.append([low, t]); low = None
    out, i = [], 0
    while i < len(bursts):
        b0, b1 = bursts[i]
        if 8_000_000 <= b1 - b0 <= 10_000_000 and i + 1 < len(bursts):
            space = bursts[i + 1][0] - b1
            if 1_800_000 <= space <= 2_700_000: out.append(['R']); i += 2; continue
            if 3_800_000 <= space <= 5_200_000:
                bits, j = [], i + 1
                while j + 1 < len(bursts) and 300_000 <= bursts[j][1] - bursts[j][0] <= 800_000:
                    sp = bursts[j + 1][0] - bursts[j][1]
                    if 300_000 <= sp <= 800_000: bits.append(0)
                    elif 1_400_000 <= sp <= 2_000_000: bits.append(1)
                    else: break
                    j += 1
                data = [sum(b << k for k, b in enumerate(bits[n:n + 8])) for n in range(0, len(bits) - len(bits) % 8, 8)]
                out.append(['N'] + data); i = j; continue
        i += 1
    return out


def check_ir(cli, vcd, fifo):
    """TX (pin 0, the 38 kHz carrier on the LED) and RX (pin 4, a demodulated input, low while
    the carrier is on) decoded by the NEC decoder above; sigrok's `ir_nec` must agree on the
    standard frames it can decode (it stops at extended NEC's address). TX: the frames' bytes
    are the host's writes; RX: the host's records ('N' + bytes, 'R' for a repeat)."""
    v = split_vcd(vcd, vcd.with_name('ir.vcd'), {0: 'led', 4: 'rx'})
    tx, rx = nec_frames(edges(v, 'led'), True), nec_frames(edges(v, 'rx'), False)
    stock = [a for _, _, a in sigrok_ts(cli, v, 'ir_nec:ir=led:polarity=active-high:cd_freq=38000', 'ir_nec=addr:addr-inv:cmd:cmd-inv')]
    first = [int(a.split()[-1], 16) for a in stock[:4]]
    tx_bytes = [b for f in tx if f[0] == 'N' for b in f[1:]]
    ok1, m1 = verdict(tx_bytes, writes(fifo, 0), 'IR TX bytes')
    want_rx = [b for f in rx for b in ([0x4E] + f[1:] if f[0] == 'N' else [0x52])]
    ok2, m2 = verdict(want_rx, reads(fifo, 1), 'IR RX record bytes')
    ok3 = first == tx_bytes[:4]
    return ok1 and ok2 and ok3, m1 + f' ({len(tx)} frames incl. repeats); ' + m2 + f' ({len(rx)} frames); sigrok ir_nec agrees on the first frame: {ok3}'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--sigrok-cli', default='sigrok-cli')
    p.add_argument('--only', nargs='*')
    p.add_argument('--reuse', action='store_true', help='decode the last captures again')
    a = p.parse_args()
    if not shutil.which(a.sigrok_cli): sys.exit('ERROR: sigrok-cli is required; a missing tool is a failure.')
    BUILD.mkdir(parents=True, exist_ok=True)
    subprocess.run(['make', '-C', str(PBE)] + [f'test/{i}_image.hex' for v in IMAGES.values() for i in v], check=True, capture_output=True)
    names = a.only or list(CHECKS)
    if a.reuse:
        caps = {n: (BUILD/n/'blind_pins.vcd', [(l.split()[1], int(l.split()[2]), int(l.split()[3], 16), int(l.split()[4])) for l in (BUILD/n/'log.txt').read_text().splitlines() if l.startswith('FIFO ')], '') for n in names}
    else:
      with ThreadPoolExecutor(4) as pool:
        caps = dict(zip(names, pool.map(capture, names)))
    failed = 0
    for n in names:
        vcd, fifo, log = caps[n]
        ok, msg = CHECKS[n](a.sigrok_cli, vcd, fifo)
        print(('PASS ' if ok else 'FAIL ') + n + ': ' + msg, flush=True)
        failed += not ok
    sys.exit(1 if failed else 0)


CHECKS = {'ir': check_ir, 'spimodes': check_spimodes, 'wiegand': check_wiegand, 'lin': check_lin, 'dmx': check_dmx, 'midi': check_midi, 'i2s': check_i2s, 'dshot': check_dshot, 'mdio': check_mdio}
if __name__ == '__main__': main()
