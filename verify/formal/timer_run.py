#!/usr/bin/env python3
"""BUG-165: the Manchester receive timer's range, by exhaustive enumeration (see timer_step.h).

1. timer_check: the C++ model (timer_step.h) against the RTL (src/pbe_line.sv), clock by clock,
   on random lines (timer_cosim.sv) for several CLKDIV and SYNC values: no mismatch allowed.
2. timer_reach: every reachable timer state for each CLKDIV in --periods and each SYNC class
   (0: SYNC = 0; 1-4: SYNC's repeats (11, 00) = no/no, yes/no, no/yes, yes/yes); no 24-bit
   (25-bit) wrap allowed; prints the exact ranges in units of CLKDIV.
Exit status non-zero on any mismatch or overflow. Results go to pbe_v1/build/formal/timer.
"""
import argparse, json, re, subprocess, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT/'pbe_v1/build/formal/timer'
COSIM = [(3, '00'), (3, '55'), (4, 'd5'), (5, 'd5'), (7, '33'), (9, 'ff'), (40, 'd5'), (1000, '55'), (65535, 'd5')]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--periods', default='3,4,5')
    p.add_argument('--classes', default='0,1,2,3,4')
    p.add_argument('--clocks', type=int, default=300000)
    a = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for exe, src in (('timer_reach', 'timer_reach.cpp'), ('timer_check', 'timer_check.cpp')):
        subprocess.run(['g++', '-O2', '-std=c++17', '-o', str(OUT/exe), str(HERE/src)], check=True)
    subprocess.run(['iverilog', '-g2012', '-o', str(OUT/'cosim.vvp'), str(HERE/'timer_cosim.sv'), str(ROOT/'src/pbe_line.sv')],
                   check=True, capture_output=True)
    failed, report = False, dict(cosim=[], reach=[])
    for period, sync in COSIM:
        trace = OUT/f'cosim_{period}_{sync}.txt'
        subprocess.run(['vvp', '-n', str(OUT/'cosim.vvp'), f'+P={period}', f'+SYNC={sync}', f'+SEED={period}',
                        f'+CLOCKS={a.clocks}', f'+OUT={trace}'], check=True, capture_output=True)
        r = subprocess.run([str(OUT/'timer_check'), str(trace)], capture_output=True, text=True)
        print(r.stdout.strip().splitlines()[-1], flush=True)
        report['cosim'].append(r.stdout.strip().splitlines()[-1]); failed |= r.returncode != 0
        trace.unlink()
    for period in map(int, a.periods.split(',')):
        for cls in map(int, a.classes.split(',')):
            r = subprocess.run([str(OUT/'timer_reach'), str(period), str(cls)], capture_output=True, text=True)
            print(r.stdout.strip(), flush=True)
            failed |= r.returncode != 0
            report['reach'].append(r.stdout.strip())
    (OUT/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print('FAIL' if failed else 'PASS: timer model equals the RTL; no reachable state wraps')
    return int(failed)
if __name__ == '__main__': sys.exit(main())
