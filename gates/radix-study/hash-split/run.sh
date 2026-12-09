#!/usr/bin/env bash
# One full bank run. A mismatch is fatal; callers must not run more arms.
set -euo pipefail
: "${S:?private root-disk scratch}" "${L:?log directory}"
bits=$1; op=$2; label=$3; D=gates/radix-study/hash-split
mkdir "$S/$label"; shift 3
unit=sxgc-hashsplit-run-$$.service
parent=$(systemctl --user show -p ControlGroup --value -- app.slice)
systemd-run --quiet --user --wait --pipe --collect --unit="$unit" --slice=app.slice -p MemoryMax=52G -p MemorySwapMax=0 -p RuntimeMaxSec=480 \
 taskset -c 48-63 env OMP_WAIT_POLICY=PASSIVE MALLOC_ARENA_MAX=2 /usr/bin/time -v \
 "$S/split" "$S/raw" 10000000000 "$S/$label" 8 "$bits" "$op" "$@" > "$L/$label.log" 2>&1
cg="/sys/fs/cgroup$parent/$unit"; for _ in {1..200}; do [[ -d $cg ]] || break; sleep .01; done
[[ $parent == /* && ! -d $cg ]]; echo "parent_cgroup_removed=$cg" >> "$L/$label.log"
grep -qx all_postings_checked=1 "$L/$label.log"
# Parse the bank journal's identities, not values discovered from this run.
python3 - "$D/logs/oracle.log" "$S/$label" <<'PY' > "$L/$label.sha256"
from pathlib import Path
import hashlib,sys
p=Path(sys.argv[2]); fields=Path(sys.argv[1]).read_text().splitlines()[1].split('\t')[4].split(';')
for field in fields[:2]:
    digest,size,path=field.split('|'); f=p/Path(path).name
    with f.open('rb') as stream: actual=hashlib.file_digest(stream,'sha256').hexdigest()
    print(actual,f.name,f.stat().st_size,flush=True)
    assert f.stat().st_size==int(size) and actual==digest,'STOP: bank identity mismatch'
print('banked tape + lexical refs and complete postings: PASS')
PY
