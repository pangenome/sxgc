#!/usr/bin/env bash
# Correctness only (no cgroup timing claims). Checks output tuples, not just hashes.
set -euo pipefail
: "${S:?built executables in private scratch}"
d=$(mktemp -d "$S/smoke.XXXXXX");trap 'rm -rf -- "$d"' EXIT
python3 - "$d" <<'PY'
from pathlib import Path
from struct import pack
from random import Random
import sys
p=Path(sys.argv[1]);r=Random(41);a=[];ends=[0]*256
for idx in range(40000):
    k1=r.choice([0,2**64-1,0xff00000100000000,r.getrandbits(64)])
    k2=r.choice([0,2**64-1,r.getrandbits(64)])
    a.append((idx*41,1+idx%101,idx,k1,k2));ends[k1>>56]+=1
for i in range(1,256): ends[i]+=ends[i-1]
p.joinpath("roots").write_bytes(pack("<256Q",*ends))
p.joinpath("seed").write_bytes(b"".join(pack("<5Q",*row) for row in sorted(a,key=lambda r:r[3]>>56)))
PY
for mode in split sort24 sort16;do "$S/thin-sort" "$d" "$mode" cold >/dev/null;done
for mode in fallback gather;do "$S/thin-reunion" "$d" "$mode" cold >/dev/null;done
for mode in permute permute-a;do "$S/thin-permute" "$d" "$mode" cold >/dev/null;done
python3 - "$d" <<'PY'
from pathlib import Path
from struct import iter_unpack
import sys
p=Path(sys.argv[1])
def rows(name,n):return list(iter_unpack(f"<{n}Q",p.joinpath(name).read_bytes()))
ref=sorted(rows("seed",5),key=lambda t:t[2]);order=sorted((r[3],r[4]) for r in ref)
for table,outputs in [("thin24",["joined","routed"]),("decorated",["routed-a"])]:
    sorted_rows=rows(table,3);idx=[r[2] for r in sorted_rows]; assert sorted(idx)==list(range(len(ref)))
    for i,(k1,k2,ptr) in enumerate(sorted_rows):
        assert (k1,ref[ptr][4])==order[i]==ref[ptr][3:]
        if table=="thin24" or i and order[i-1][0]==k1 or i+1<len(ref) and order[i+1][0]==k1: assert k2==order[i][1]
    for out in outputs:assert rows(out,2)==[ref[j][:2] for j in idx]
print("synthetic: exact ordinal permutation, k1/k2 order and every joined/routed payload tuple OK for both variants")
PY
