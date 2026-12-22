#!/usr/bin/env python3
"""Prove that two coverage points the campaign leaves unhit cannot be hit (D145, GAPS.md).

Each proof appends one observation-only assertion to a scratch copy of the RTL (tracked files
are never changed) and runs SymbiYosys with ABC's PDR (unbounded, any input sequence after a
reset):
  line_drive   pbe_line: in T_RUN the transmitter drives in every clock but the kick clock, so
               `manch && tmid && drive` (pbe_line.sv, the second-half branch) never sees drive 0
  bsync_need   pbe_bsync: susp (suspend transmission) is only set together with after, so need
               is 3 or 11, never 19 (need[4], need[2] never 1; need[1:0] always 3)
Run from pbe_v1/ with the OSS CAD Suite on PATH: python3 ../verify/coverage/unreachable.py
"""
from pathlib import Path
import subprocess,sys
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'pbe_v1/build/coverage/unreachable'
PROOFS={
 'line_drive':('pbe_line','if (f_past && rst_n && !clear && ts == T_RUN && !kick) assert(drive);'),
 'bsync_need':('pbe_bsync','if (f_past && rst_n) assert(!(susp && !after));'),
}
def run(name):
 module,check=PROOFS[name]
 d=OUT/name;d.mkdir(parents=True,exist_ok=True)
 src=(ROOT/'src'/(module+'.sv')).read_text()
 prop=('\n  reg f_past = 0;\n  always @(posedge clk) begin\n    f_past <= 1;\n'
       '    if (!f_past) assume(!rst_n);\n    '+check+'\n  end\n')
 (d/'dut.sv').write_text(src.replace('endmodule',prop+'\nendmodule'))
 (d/'proof.sby').write_text(f'[options]\nmode prove\n[engines]\nabc pdr\n[script]\nread -formal -sv dut.sv\n'
                            f'prep -top {module}\nasync2sync\ndffunmap\n[files]\ndut.sv\n')
 r=subprocess.run(['sby','-f','proof.sby'],cwd=d,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 ok=r.returncode==0 and 'DONE (PASS' in r.stdout
 print(name,'PASS' if ok else 'FAIL')
 return ok
if __name__=='__main__':
 sys.exit(0 if all([run(n) for n in PROOFS]) else 1)
