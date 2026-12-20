import sys, hashlib, os
from pathlib import Path
def base(p):
 p=Path(p)
 return p/'range-fragment' if (p/'range-fragment').is_dir() else p
def sha(p):
 h=hashlib.sha256(); h.update(Path(p).read_bytes()); return h.hexdigest()
A=base(sys.argv[1]); B=base(sys.argv[2]); G=int(sys.argv[3])
rels=['range-plan.txt','ranges.txt']
for g in range(G):
 rels += [f'fragments/frag.{g}', f'full/range.{g}/chi', f'full/range.{g}/tail', f'wires/local.{g}', f'carries/carry.{g}']
bad=[]; missing=[]
for r in rels:
 pa,pb=A/r,B/r
 if not pa.is_file() or not pb.is_file(): missing.append(r); continue
 if sha(pa)!=sha(pb): bad.append(r)
print(f'{"PASS" if not bad and not missing else "FAIL"} {A} vs {B} files={len(rels)} identical={len(rels)-len(bad)-len(missing)} diff={len(bad)} missing={len(missing)}')
if bad: print('DIFF',bad[:10])
if missing: print('MISSING',missing[:10])
