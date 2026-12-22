#!/usr/bin/env python3
"""List every RTL source point the merged campaign missed (D145).

Reads build/coverage/merged<tag>.dat, coalesces points across hierarchies and benches exactly as
summarize.py does (a point is covered if any instance hits it), keeps src/ only, and writes
gaps<tag>.json and gaps<tag>.md: missed line, branch and expression points with their source
line, and missed toggle points grouped by signal (which bits, which directions).
"""
import argparse,json,re
from collections import defaultdict
from pathlib import Path
from summarize import points,logical_key,PBE,B

def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--tag',default='');a=ap.parse_args()
 logical={}
 for m,count in points(B/('merged'+a.tag+'.dat')):
  file=Path(m.get('f',''));kind=m.get('t','unknown');name=m.get('o','')
  original=PBE/'src'/file.name
  if not original.exists() or file.parent.name!='src' or kind=='user':continue
  limit=original.read_text().splitlines().index('endmodule')+1
  if int(m.get('l','0'))>=limit or name.startswith('pbe_cov_'):continue
  key=logical_key(file.name,kind,m)
  logical[key]=logical.get(key,0)+count
 lines={f.name:f.read_text().splitlines() for f in (PBE/'src').glob('*.sv')}
 missed=defaultdict(list);toggles=defaultdict(lambda:defaultdict(set))
 for (filename,kind,meta),count in sorted(logical.items(),key=lambda kv:(kv[0][0],int(dict(kv[0][2]).get('l','0')))):
  if count:continue
  m=dict(meta);line=int(m.get('l','0'))
  if kind=='toggle':
   sig=m.get('o','');base,_,direction=sig.rpartition(':')
   mm=re.match(r'(.*?)(\[\d+\])?$',base);signal=mm.group(1);bit=(mm.group(2) or '')
   toggles[(filename,line,m.get('page','').split('/')[-1],signal)][bit].add(direction)
  else:
   missed[kind].append(dict(file=filename,line=line,column=m.get('n',''),point=m.get('o',''),source=lines[filename][line-1].strip()))
 tog=[dict(file=f,line=l,module=mod,signal=s,bits={b or '-':sorted(d) for b,d in sorted(bits.items())}) for (f,l,mod,s),bits in sorted(toggles.items())]
 (B/('gaps'+a.tag+'.json')).write_text(json.dumps(dict(missed=missed,toggle_signals=tog),indent=2)+'\n')
 out=[f'# Missed RTL points ({B/("merged"+a.tag+".dat")})','']
 for kind in sorted(missed):
  out+=[f'## {kind}: {len(missed[kind])}','','| file:line | point | source |','|---|---|---|']
  out+=[f"| {r['file']}:{r['line']} | `{r['point']}` | `{r['source'][:90]}` |" for r in missed[kind]]+['']
 out+=[f'## toggle: {sum(len(d) for t in tog for d in t["bits"].values())} points in {len(tog)} signals','','| file:line | module | signal | bits (directions) |','|---|---|---|---|']
 for t in tog:
  bits=', '.join(f"{b}{'' if d==['0->1','1->0'] else ' '+'/'.join(d)}" for b,d in t['bits'].items())
  out.append(f"| {t['file']}:{t['line']} | {t['module']} | `{t['signal']}` | {bits[:200]} |")
 (B/('gaps'+a.tag+'.md')).write_text('\n'.join(out)+'\n')
 print({k:len(v) for k,v in missed.items()},'toggle signals',len(tog))
if __name__=='__main__':main()
