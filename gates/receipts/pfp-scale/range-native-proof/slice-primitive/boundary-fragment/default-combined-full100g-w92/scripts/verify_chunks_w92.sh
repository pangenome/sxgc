#!/bin/bash
# W92 chunk verification: full 512-range selfcheck, external SHA-256 vs
# groups.ndjson and W47/W57, and matched-boundary canonical verify/convert
# (111/512 match W37/M5; plan/ranges must be byte-identical to W57/W82).
set -u
W=/mnt/nvme1n1/erikg/w92/100g-default
D=$W/scratch/.xsa-pfp-9664dd677c7f5b31
RF=$D/range-fragment-work/range-fragment
R=$(cd "$(dirname "$0")/.." && pwd)
V=$R/logs/verify
U=$R/scripts
M=/mnt/nvme1n1/erikg/m5/100g-w64-L64/work/range-fragment/full
mkdir -p "$V/convert" "$V/parallel"
/usr/bin/time -v -o "$V/chunk-selfcheck.time.txt" \
  "$U/chi_chunks_selfcheck" "$RF" 100000000001 \
  > "$V/chunk-selfcheck.txt" 2> "$V/chunk-selfcheck.stderr.txt"
echo $? > "$V/chunk-selfcheck.rc"
( cd "$RF/full" && for g in $(seq 0 511); do sha256sum "range.$g/chi"; done ) > "$V/chi-file-sha256.txt"
python3 - "$RF" "$V" <<'PY'
import json, pathlib, sys
RF=pathlib.Path(sys.argv[1]); V=pathlib.Path(sys.argv[2])
groups={}
for l in (RF/'groups.ndjson').read_text().splitlines():
    e=json.loads(l); groups[e['g']]=e['record']['chi']['sha256']
bad=[]; shas={}
for line in (V/'chi-file-sha256.txt').read_text().splitlines():
    sha,path=line.split(); g=int(path.split('range.')[1].split('/')[0]); shas[g]=sha
    if sha!=groups[g]: bad.append((g,sha,groups[g]))
(V/'chi-file-sha256-check.txt').write_text(f'files=512 unique={len(set(groups.values()))} mismatches={len(bad)} bad={bad[:5]}\n')
def load(p):
    d={}
    for l in pathlib.Path(p).read_text().splitlines():
        e=json.loads(l); d[e['g']]=e['record']['chi']['sha256']
    return d
w47=load('/mnt/nvme1n1/erikg/w47/100g-wide256/work/range-fragment/groups.ndjson')
w57=load('/mnt/nvme1n1/erikg/w57/100g-default/scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment/groups.ndjson')
w82=load('/mnt/nvme1n1/erikg/w82/100g-default/scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment/groups.ndjson')
lines=[]
for g in range(512):
    h=shas[g]
    lines.append(f"range={g} sha256={h} w47_sha256={w47.get(g)} w57_sha256={w57.get(g)} w82_sha256={w82.get(g)} byte_identical_w47={int(h==w47.get(g))} byte_identical_w57={int(h==w57.get(g))} byte_identical_w82={int(h==w82.get(g))}")
(V/'matched-w47-byte-identical.txt').write_text('\n'.join(lines)+'\n')
def read_ranges(p):
    ls=pathlib.Path(p).read_text().splitlines(); out=[]
    for l in ls[2:]:
        t=l.split(); out.append((int(t[1]),int(t[4]),int(t[5])))
    return out
w=read_ranges(RF/'ranges.txt')
m=read_ranges('/mnt/nvme1n1/erikg/m5/100g-w64-L64/work/range-fragment/ranges.txt')
matched=[g for g,(gg,rb,re) in enumerate(w) if (rb,re)==(m[g][1],m[g][2])]
(V/'matched-ranges.txt').write_text(','.join(map(str,matched))+'\n')
PY
matched=$(cat "$V/matched-ranges.txt")
run_one() {
  g=$1; C=$RF/full/range.$g/chi; tmp=$V/convert/conv.$g.chi
  out=$("$U/chi_witness_chunks_test" verify "$C" "$M/range.$g/chi" 100000000001 2>"$V/parallel/verify.$g.err") && vrc=0 || vrc=$?
  echo "range=$g $out" > "$V/parallel/verify.$g.txt"; echo $vrc > "$V/parallel/verify.$g.rc"
  out2=$("$U/chi_witness_chunks_test" convert "$M/range.$g/chi" "$tmp" 100000000001 2>"$V/parallel/convert.$g.err") && crc=0 || crc=$?
  if [ $crc -eq 0 ]; then
    s1=$(sha256sum "$C" | cut -d' ' -f1); s2=$(sha256sum "$tmp" | cut -d' ' -f1)
    if [ "$s1" != "$s2" ]; then echo "range=$g CONVERT_DIFF got=$s2 want=$s1" > "$V/parallel/convert.$g.txt"; crc=1
    else echo "range=$g $out2 BYTE_IDENTICAL sha256=$s1" > "$V/parallel/convert.$g.txt"; fi
  else echo "range=$g CONVERT_FAIL" > "$V/parallel/convert.$g.txt"; fi
  rm -f "$tmp"; echo $crc > "$V/parallel/convert.$g.rc"
}
export -f run_one; export RF V U M
echo "$matched" | tr ',' '\n' | xargs -P 8 -n 1 bash -c 'run_one "$0"'
python3 - "$V" <<'PY'
from pathlib import Path
import sys
V=Path(sys.argv[1])
matched=[int(x) for x in (V/'matched-ranges.txt').read_text().strip().split(',')]
vrc=crc=0; vlines=[]; clines=[]
for g in matched:
    vrc=max(vrc,int((V/'parallel'/f'verify.{g}.rc').read_text().strip()))
    crc=max(crc,int((V/'parallel'/f'convert.{g}.rc').read_text().strip()))
    vlines.append((V/'parallel'/f'verify.{g}.txt').read_text().strip())
    clines.append((V/'parallel'/f'convert.{g}.txt').read_text().strip())
(V/'chunk-verify-matched.txt').write_text('\n'.join(vlines)+'\n')
(V/'chunk-convert-matched.txt').write_text('\n'.join(clines)+'\n')
(V/'chunk-verify-matched.rc').write_text(f'{vrc}\n')
(V/'chunk-convert-matched.rc').write_text(f'{crc}\n')
PY
