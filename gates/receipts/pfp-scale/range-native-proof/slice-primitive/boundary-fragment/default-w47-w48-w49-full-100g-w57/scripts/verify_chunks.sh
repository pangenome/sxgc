#!/bin/bash
# W57 chunk verification: full 512-range selfcheck, external SHA-256 vs groups.ndjson,
# and matched-boundary canonical verify/convert (111/512 match W37/M5; 401 differ).
set -u
W=/mnt/nvme1n1/erikg/w57/100g-default
D=$W/scratch/.xsa-pfp-9664dd677c7f5b31
RF=$D/range-fragment-work/range-fragment
V=/tmp/w57-artifacts/verify
U=/tmp/w57-artifacts/chi-unit
M=/mnt/nvme1n1/erikg/m5/100g-w64-L64/work/range-fragment/full
mkdir -p "$V/convert" "$V/parallel"
/usr/bin/time -v -o "$V/chunk-selfcheck.time.txt" \
  "$U/chi_chunks_selfcheck" "$RF" 100000000001 \
  > "$V/chunk-selfcheck.txt" 2> "$V/chunk-selfcheck.stderr.txt"
echo $? > "$V/chunk-selfcheck.rc"
( cd "$RF/full" && for g in $(seq 0 511); do sha256sum "range.$g/chi"; done ) > "$V/chi-file-sha256.txt"
python3 - <<'PY'
import json, pathlib
V=pathlib.Path('/tmp/w57-artifacts/verify')
RF=pathlib.Path('/mnt/nvme1n1/erikg/w57/100g-default/scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment')
groups={}
for l in (RF/'groups.ndjson').read_text().splitlines():
    e=json.loads(l); groups[e['g']]=e['record']['chi']['sha256']
bad=[]
for line in (V/'chi-file-sha256.txt').read_text().splitlines():
    sha,path=line.split()
    g=int(path.split('range.')[1].split('/')[0])
    if sha!=groups[g]: bad.append((g,sha,groups[g]))
(V/'chi-file-sha256-check.txt').write_text(f'files=512 unique={len(set(groups.values()))} mismatches={len(bad)} bad={bad[:5]}\n')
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
python3 - <<'PY'
from pathlib import Path
V=Path('/tmp/w57-artifacts/verify')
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
