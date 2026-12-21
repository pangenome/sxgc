#!/bin/bash
# W113 post-run exact verification against the W109/W92 canonical reference and
# W92 exactness artifacts (read-only).
set -u
W=/mnt/nvme1n1/erikg/w113/100g-default
S109=/mnt/nvme1n1/erikg/w109/100g-default
S92=/mnt/nvme1n1/erikg/w92/100g-default
R=$(cd "$(dirname "$0")/.." && pwd)
V=$R/logs/verify
mkdir -p "$V"
if [ -f "$W/out/index" ]; then
  /usr/bin/time -v -o "$V/sha-time.txt" sha256sum "$W/out/index" > "$V/index.sha256" 2> "$V/sha.err"
  stat -c %s "$W/out/index" > "$V/index-size.txt"
  if [ -f "$S109/out/index" ]; then
    /usr/bin/time -v -o "$V/reference-sha-time.txt" sha256sum "$S109/out/index" > "$V/reference.sha256" 2> "$V/reference-sha.err"
    /usr/bin/time -v -o "$V/cmp-time.txt" cmp "$W/out/index" "$S109/out/index" > "$V/cmp.txt" 2> "$V/cmp.err"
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
repo=R.parents[3]
w92r=repo/'gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/default-combined-full100g-w92'
groups={}
for l in (w92r/'logs'/'groups.ndjson').read_text().splitlines():
    e=json.loads(l); groups[e['g']]=e['record']['chi']['sha256']
matched={}
for l in (w92r/'logs'/'verify'/'matched-w47-byte-identical.txt').read_text().splitlines():
    f=dict(t.split('=',1) for t in l.split() if '=' in t)
    if 'range' in f and 'sha256' in f: matched[int(f['range'])]=f['sha256']
bad=[]; shas={}; lines=[]
for line in (V/'chi-file-sha256.txt').read_text().splitlines():
    sha,path=line.split(); g=int(path.split('range.')[1].split('/')[0]); shas[g]=sha
    if sha!=groups[g]: bad.append(('w92-groups',g,sha,groups[g]))
    if sha!=matched.get(g): bad.append(('w92-matched',g,sha,matched.get(g)))
    lines.append(f"range={g} sha256={sha} w92_groups_sha256={groups[g]} w92_matched_sha256={matched.get(g)} byte_identical_w92={int(sha==groups[g] and sha==matched.get(g))}")
(V/'chi-file-sha256-check.txt').write_text(f"files={len(shas)} unique={len(set(shas.values()))} mismatches={len(bad)} bad={bad[:5]}\n")
(V/'chi-byte-identical-w92.txt').write_text('\n'.join(lines)+'\n')
PY
  python3 - "$RF" "$V" "$S109" "$S92" "$R" <<'PY'
import hashlib, pathlib, sys
RF=pathlib.Path(sys.argv[1]); V=pathlib.Path(sys.argv[2]); S109=pathlib.Path(sys.argv[3]); S92=pathlib.Path(sys.argv[4]); R=pathlib.Path(sys.argv[5])
w92rf=S92/'scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment'
w109rf=S109/'scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment'
out=[]
for name in ('range-plan.txt','ranges.txt','trailer'):
    p=RF/name
    a=hashlib.sha256(p.read_bytes()).hexdigest()
    q=w92rf/name
    b=hashlib.sha256(q.read_bytes()).hexdigest() if q.is_file() else None
    b109=hashlib.sha256((w109rf/name).read_bytes()).hexdigest() if (w109rf/name).is_file() else None
    out.append(f"{name} bytes={p.stat().st_size} sha256={a} w92_bytes={q.stat().st_size if q.is_file() else 'NA'} w92_sha256={b} w109_sha256={b109} byte_identical_w92={int(a==b)} byte_identical_w109={int(a==b109)}")
(V/'plan-ranges-trailer-compare-w92.txt').write_text('\n'.join(out)+'\n')
PY
fi
echo done
