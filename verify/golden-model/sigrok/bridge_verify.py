#!/usr/bin/env python3
"""The UART <-> I2C bridge (D103) through sigrok's stock decoders and a Python model.

tb_bridge_random (pbe_v1/test) runs random commands with +VCD and prints every command (CMD)
and reply (REPLY). Its four bus pins are rewritten as a 1 ns VCD and decoded by sigrok-cli:
`uart` (115200 8N1, LSB first) on the terminal's TXD (commands) and on the chip's TXD
(replies), and `i2c` on SDA/SCL. A model written here from the command format in
bridge_i2c.pbe's header (not from the program or the bench) turns the commands into the
expected I2C transactions (START, address, data, ACK/NACK, STOP) and replies, given a register
target at 0x50 (0xF0-0xFF write-protected) and no other device. Every decoded byte must equal
the model's: commands, replies and the bus. A missing sigrok-cli is a failure.
"""
import argparse, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from proto2_verify import ROOT, PBE, TEST, SRC, SRAM_MODEL, rewrite_vcd

BUILD = PBE / 'build/sigrok_bridge'
PINS = {'uart_rx_line': 'term', 'chip_txd': 'chip', 'sda': 'sda', 'scl': 'scl'}


def model(commands, mem):
    """Expected I2C transactions and replies. A transaction: list of (kind, byte, ack)."""
    bus, replies, ptr = [], [], None
    for c in commands:
        if c[0] == 0x57:
            a, n, d = c[1], c[2], c[3:]
            t = [('addr', a, a >> 1 == 0x50)]
            if a >> 1 != 0x50:
                replies.append([0x01])
            else:
                reply = 0x00
                for i, b in enumerate(d):
                    if i == 0:
                        ptr = b; t.append(('data', b, True)); continue
                    ok = ptr < 0xF0
                    t.append(('data', b, ok))
                    if not ok:
                        reply = 0x02; break
                    mem[ptr] = b; ptr = (ptr + 1) & 255
                replies.append([reply])
            bus.append(t)
        elif c[0] == 0x52:
            a, n = c[1], c[2]
            t = [('addr', a, a >> 1 == 0x50)]
            if a >> 1 != 0x50:
                replies.append([0x01])
            else:
                data = []
                for i in range(n):
                    data.append(mem[ptr]); t.append(('read', mem[ptr], i < n - 1)); ptr = (ptr + 1) & 255
                if n == 0:   # one byte clocked, NACKed and dropped (BUG-209)
                    t.append(('read', mem[ptr], False)); ptr = (ptr + 1) & 255
                replies.append([0x00] + data)
            bus.append(t)
        else:
            replies.append([0xFF])
    return bus, replies


def decode_uart(cli, vcd, ch):
    res = subprocess.run([cli, '-i', str(vcd), '-I', 'vcd', '-P',
                          f'uart:rx={ch}:baudrate=115200:data_bits=8:parity=none:stop_bits=1.0:bit_order=lsb-first:format=hex',
                          '-A', 'uart=rx-data'], capture_output=True, text=True, check=True)
    return [int(l.split(': ', 1)[1], 16) for l in res.stdout.splitlines() if ': ' in l]


def decode_i2c(cli, vcd):
    res = subprocess.run([cli, '-i', str(vcd), '-I', 'vcd', '-P', 'i2c:scl=scl:sda=sda:address_format=unshifted',
                          '-A', 'i2c'], capture_output=True, text=True, check=True)
    events = [l.split(': ', 1)[1] for l in res.stdout.splitlines() if ': ' in l]
    trans, cur, last = [], None, None
    for e in events:
        if e.startswith('Start'):           # Start or Start repeat
            cur = []; trans.append(cur)
        elif e.startswith(('Address read: ', 'Address write: ')):
            last = ('addr', int(e.split(': ')[1], 16)); 
        elif e.startswith(('Data write: ', 'Data read: ')):
            last = ('read' if 'read' in e else 'data', int(e.split(': ')[1], 16))
        elif e in ('ACK', 'NACK') and last is not None and cur is not None:
            cur.append((last[0], last[1], e == 'ACK')); last = None
        elif e in ('Read', 'Write'):
            pass
    return trans


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--sigrok-cli', default='sigrok-cli')
    p.add_argument('--seed', type=int, default=7)
    p.add_argument('--cmds', type=int, default=40)
    a = p.parse_args()
    if not shutil.which(a.sigrok_cli):
        sys.exit('ERROR: sigrok-cli is required; a missing tool is a failure, never a skipped pass.')
    BUILD.mkdir(parents=True, exist_ok=True)
    subprocess.run(['make', '-C', str(PBE), 'test/bridge_image.hex'], check=True, capture_output=True)
    shutil.copyfile(TEST / 'bridge_image.hex', BUILD / 'bridge_image.hex')
    sim = BUILD / 'bridge_random.vvp'
    subprocess.run(['iverilog', '-g2012', '-DFUNCTIONAL', '-I', str(TEST), '-o', str(sim), str(TEST / 'tb_bridge_random.sv')]
                   + [str(s) for s in SRC + SRAM_MODEL], check=True, capture_output=True)
    log = subprocess.run(['vvp', '-n', str(sim), '+VCD', f'+SEED={a.seed}', f'+CMDS={a.cmds}'], cwd=BUILD,
                         capture_output=True, text=True).stdout
    if 'PASS: UART <-> I2C bridge, random commands' not in log:
        print(log[-2000:]); sys.exit('FAIL: tb_bridge_random itself failed')
    cmds = [[int(x, 16) for x in l.split()[1:]] for l in log.splitlines() if l.startswith('CMD ')]
    reps = [[int(x, 16) for x in l.split()[1:]] for l in log.splitlines() if l.startswith('REPLY ')]
    vcd = BUILD / 'bridge.vcd'
    rewrite_vcd(BUILD / 'tb_bridge_random_pins.vcd', vcd, PINS)
    bus, replies = model(cmds, [i ^ 0x5A for i in range(256)])
    bad = []
    term = decode_uart(a.sigrok_cli, vcd, 'term')
    chip = decode_uart(a.sigrok_cli, vcd, 'chip')
    if term != [b for c in cmds for b in c]: bad.append('UART commands decoded differ from those sent')
    if chip != [b for r in replies for b in r]: bad.append(f'UART replies decoded {chip[:20]} != model {[b for r in replies for b in r][:20]}')
    if reps != replies: bad.append('the bench\'s replies differ from the model\'s')
    i2c = decode_i2c(a.sigrok_cli, vcd)
    if i2c != bus:
        for k, (x, y) in enumerate(zip(i2c, bus)):
            if x != y: bad.append(f'I2C transaction {k}: decoded {x}, model {y}'); break
        if len(i2c) != len(bus): bad.append(f'{len(i2c)} I2C transactions decoded, model {len(bus)}')
    if bad:
        print('FAIL bridge:'); [print('  ' + b) for b in bad[:10]]; sys.exit(1)
    print(f'PASS bridge: seed {a.seed}, {len(cmds)} commands, {len(term)} command bytes, {len(chip)} reply bytes, '
          f'{len(bus)} I2C transactions ({sum(len(t) for t in bus)} bytes with ACK/NACK) decoded by sigrok uart and i2c, '
          'equal to the Python model of the command format')
if __name__ == '__main__': main()
