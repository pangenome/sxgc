#!/bin/bash
# W118 post-run exact verification against the read-only W113 canonical reference
# (pin 312958d1..., 69,146,841,904 B) and W113/W92 exactness artifacts.
set -u
W=/mnt/nvme1n1/erikg/w118/100g-default
S113=/mnt/nvme1n1/erikg/w113/100g-default
S92=/mnt/nvme1n1/erikg/w92/100g-default
R=$(cd "$(dirname "$0")/.." && pwd)
V=$R/logs/verify
mkdir -p "$V"
if [ -f "$W/out/index" ]; then
  /usr/bin/time -v -o "$V/sha-time.txt" sha256sum "$W/out/index" > "$V/index.sha256" 2> "$V/sha.err"
  stat -c %s "$W/out/index" > "$V/index-size.txt"
  if [ -f "$S113/out/index" ]; then
    /usr/bin/time -v -o "$V/reference-sha-time.txt" sha256sum "$S113/out/index" > "$V/reference.sha256" 2> "$V/reference-sha.err"
    /usr/bin/time -v -o "$V/cmp-time.txt" cmp "$W/out/index" "$S113/out/index" > "$V/cmp.txt" 2> "$V/cmp.err"
    rc=$?
    echo "cmp_rc=$rc" > "$V/cmp-rc.txt"
  fi
  if [ -f "$S92/out/index" ]; then
    /usr/bin/time -v -o "$V/reference-w92-sha-time.txt" sha256sum "$S92/out/index" > "$V/reference-w92.sha256" 2> "$V/reference-w92-sha.err"
    /usr/bin/time -v -o "$V/cmp-w92-time.txt" cmp "$W/out/index" "$S92/out/index" > "$V/cmp-w92.txt" 2> "$V/cmp-w92.err"
    rc=$?
    echo "cmp_rc=$rc" > "$V/cmp-w92-rc.txt"
  fi
fi
D=$(ls -d "$W"/scratch/.xsa-pfp-* 2>/dev/null | head -1)
RF=$D/range-fragment-work/range-fragment
if [ -d "$RF/full" ]; then
  ( cd "$RF/full" && for g in $(seq 0 511); do sha256sum "range.$g/chi"; done ) > "$V/chi-file-sha256.txt"
  python3 - "$RF" "$V" "$R" <<'PY'
import json, pathlib, sys
RF=pathlib.Path(sys.argv[1]); V=pathlib.Path(sys.argv[2]); R=pathlib.Path(sys.argv[3])
w113r=R.parent/'one-day-combined-100g-w113'
groups={}
for l in (w113r/'logs'/'groups.ndjson').read_text().splitlines():
    e=json.loads(l); groups[e['g']]=e['record']['chi']['sha256']
bad=[]; shas={}; lines=[]
for line in (V/'chi-file-sha256.txt').read_text().splitlines():
    sha,path=line.split(); g=int(path.split('range.')[1].split('/')[0]); shas[g]=sha
    if sha!=groups[g]: bad.append(('w113-groups',g,sha,groups[g]))
    lines.append(f"range={g} sha256={sha} w113_groups_sha256={groups[g]} byte_identical_w113={int(sha==groups[g])}")
(V/'chi-file-sha256-check.txt').write_text(f"files={len(shas)} unique={len(set(shas.values()))} mismatches={len(bad)} bad={bad[:5]}\n")
(V/'chi-byte-identical-w113.txt').write_text('\n'.join(lines)+'\n')
PY
  python3 - "$RF" "$V" "$S113" "$S92" "$R" <<'PY'
import hashlib, pathlib, sys
RF=pathlib.Path(sys.argv[1]); V=pathlib.Path(sys.argv[2]); S113=pathlib.Path(sys.argv[3]); S92=pathlib.Path(sys.argv[4]); R=pathlib.Path(sys.argv[5])
w92rf=S92/'scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment'
w113rf=S113/'scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment'
out=[]
for name in ('range-plan.txt','ranges.txt','trailer'):
    p=RF/name
    a=hashlib.sha256(p.read_bytes()).hexdigest()
    q=w92rf/name
    b=hashlib.sha256(q.read_bytes()).hexdigest() if q.is_file() else None
    b113=hashlib.sha256((w113rf/name).read_bytes()).hexdigest() if (w113rf/name).is_file() else None
    out.append(f"{name} bytes={p.stat().st_size} sha256={a} w92_bytes={q.stat().st_size if q.is_file() else 'NA'} w92_sha256={b} w113_sha256={b113} byte_identical_w92={int(a==b)} byte_identical_w113={int(a==b113)}")
(V/'plan-ranges-trailer-compare-w113.txt').write_text('\n'.join(out)+'\n')
PY
fi
echo done
