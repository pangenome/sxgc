#!/usr/bin/env bash
# S contains the four study executables plus parse (built from product parse.cpp).
set -euo pipefail
: "${S:?study scratch directory}"
d=$(mktemp -d "$S/check.XXXXXX"); trap 'rm -rf -- "$d"' EXIT
mkdir "$d/data" "$d/hash" "$d/ref"
python3 - "$d/raw" <<'PY'
import pathlib,random,sys
r=random.Random(41)
words=[b"a"*40+b"A",b"a"*40+b"B",b"\x00\xff",b"hello ",b" world!",b"a"*75]
pathlib.Path(sys.argv[1]).write_bytes(b"".join(r.choice(words) for i in range(20000)))
PY
n=$(stat -c %s "$d/raw"); "$S/prepare" "$d/raw" "$n" "$d/data" 2
expected=$("$S/study" seed "$d/data" "$d/data/seed" - 2 65536 nvme0n1 | grep fingerprint)
for mode in ram-base ram-gene ram-bit base ping8 ping16 hybrid8 hybrid16 top8 top16; do
    cp "$d/data/seed" "$d/A"; rm -f "$d/B"
    got=$("$S/study" "$mode" "$d/data" "$d/A" "$d/B" 2 65536 nvme0n1 | grep fingerprint)
    test "$got" = "$expected" || { echo "$mode: bad multiset"; exit 1; }
done
"$S/parse" "$d/raw" "$d/ref" 2 33554432 33554432
"$S/hash" "$d/raw" "$n" "$d/hash" 2 3
cmp "$d/hash/parse" "$d/ref/parse.u64"; cmp "$d/hash/refs" "$d/ref/phrases.ref"
python3 - "$d/hash" <<'PY'
from pathlib import Path
import sys,struct
p=Path(sys.argv[1]); pos=p.joinpath("lists").read_bytes(); tape=[v for v, in struct.iter_unpack("<Q",p.joinpath("parse").read_bytes())]; groups=[]; start=0
for i,(head,stride,count) in enumerate(struct.iter_unpack("<QQQ",p.joinpath("refs").read_bytes())):
    values=[v for v, in struct.iter_unpack("<Q",pos[8*start:8*(start+count)])];start+=count
    assert head==values[0] and values==sorted(set(values));groups.extend((v,i) for v in values)
assert len(pos)==8*len(tape)==8*start and [i for v,i in sorted(groups)]==tape
PY
echo "order, multisets, forced collisions, byte-identical tape and refs, and lexical/position postings: OK"
