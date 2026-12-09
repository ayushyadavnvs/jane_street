#!/usr/bin/env python3
"""D102 link mutants (BRIDGE_VERIFICATION_TODO.md 5) in frozen scratch copies; never the checkout.

Each mutant runs the link's checks: `make test-link` (tb_link, tb_bridge, tb_bridge_random) and
the link profile of the random differential (`make diff-link`), both even if the first fails.
A mutant is caught when a check fails with a diagnosed reason (mutate.run_check's rules).
"""
import argparse, hashlib, json, os, shutil, tempfile
from pathlib import Path
from mutate import run_check, IGNORE, SNAPSHOT
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'pbe_v1/build/link_mutations'
MV = ("assign link_mv[e]  = link_en[e] && !rx_empty[e] && !tx_full[O] && !host_txw[O]\n"
      "                         && !rx_flush[e] && !tx_flush[O];")
MUTANTS = [
 ('L01', 'two pushes in one clock (host and link)', MV, MV.replace(' && !host_txw[O]', '')),
 ('L02', 'double pop (host read while linked)', "(rd_done && rd_addr == FIFO_ADDR && !link_en[e]) || link_mv[e]",
  "(rd_done && rd_addr == FIFO_ADDR) || link_mv[e]"),
 ('L03', 'raw full instead of the mark-aware full', MV, MV.replace('!tx_full[O]', "tx_count[O*5+:5] != 5'd16")),
 ('L04', 'no flush gating of a move', MV, MV.replace('\n                         && !rx_flush[e] && !tx_flush[O];', ';')),
 ('L05', 'TX FIFO din from the wrong engine', ".din  (host_txw[e] ? wr_data : rx_dout[O*8+:8]),",
  ".din  (host_txw[e] ? wr_data : rx_dout[e*8+:8]),"),
]
CHECK = ('make -s test-link PYTHON={py}; a=$?; make -s diff-link PYTHON={py}; b=$?; '
         'echo "test-link=$a diff-link=$b"; exit $((a|b))')


def main():
    p = argparse.ArgumentParser(); p.add_argument('--only', nargs='*'); p.add_argument('--timeout', type=int, default=1800)
    a = p.parse_args(); OUT.mkdir(parents=True, exist_ok=True)
    py = shutil.which('python3'); env = os.environ.copy(); results = []
    with tempfile.TemporaryDirectory(prefix='link-mutants-') as temp:
        snapshot = Path(temp)/'baseline'
        for part in SNAPSHOT: shutil.copytree(ROOT/part, snapshot/part, symlinks=True, ignore=IGNORE)
        for mid, what, before, after in MUTANTS:
            if a.only and mid not in a.only: continue
            scratch = Path(temp)/mid; shutil.copytree(snapshot, scratch, symlinks=True)
            path = scratch/'src/tt_um_pbe.sv'; text = path.read_text()
            if text.count(before) != 1: raise RuntimeError(f'{mid}: expected one site, got {text.count(before)}')
            path.write_text(text.replace(before, after))
            r = run_check(['bash', '-c', CHECK.format(py=py)], scratch/'pbe_v1', env, a.timeout, OUT/(mid+'.log.gz'))
            r.update(id=mid, what=what, before=before, after=after,
                     mutant_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            (OUT/(mid+'.json')).write_text(json.dumps(r, indent=2)+'\n'); results.append(r)
            print(mid, r['status'], r['first_failing_check'], (r['first_failure'] or '')[:200], flush=True)
    report = dict(total=len(results), caught=sum(r['status'] == 'caught' for r in results), results=results)
    (OUT/'summary.json').write_text(json.dumps(report, indent=2)+'\n')
    print(f"{report['caught']}/{report['total']} link mutants caught")
    return int(report['caught'] != report['total'])
if __name__ == '__main__': raise SystemExit(main())
