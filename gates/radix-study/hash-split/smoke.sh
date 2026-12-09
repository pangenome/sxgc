#!/usr/bin/env bash
set -euo pipefail
: "${S:?private scratch with split and product parse}"
d=$(mktemp -d "$S/check.XXXXXX"); trap 'rm -rf -- "$d"' EXIT
mkdir "$d/ref" "$d/normal" "$d/forced"
python3 - "$d/raw" <<'PY'
import pathlib, random, sys
r=random.Random(8989)
def hit(s):
    h=1469598103934665603
    for b in s: h=((h^b)*1099511628211)&((1<<64)-1)
    return h%31==0
# The later lexical suffix occurs first in text. Find a trigger with no
# intervening start in the common prefix; assert the inversion below as well.
while True:
    head=r.randbytes(8)+b'a'*32
    if hit(head[:8]) and not any(hit(head[p:p+8]) for p in range(1,31)): break
chunks=[head+s+b'g'*13 for s in [b'Z',b'A']]
pathlib.Path(sys.argv[1]).write_bytes(b''.join(chunks)*25000)
PY
n=$(stat -c%s "$d/raw")
"$S/parse" "$d/raw" "$d/ref" 4 33554432 268435456
for spec in 'normal 64' 'forced wide:0'; do
  read -r name bits <<< "$spec"; "$S/split" "$d/raw" "$n" "$d/$name" 4 "$bits" thin > "$d/$name.log"
  grep -E '^(phase=|records=|prefix_tied_types=|merge_collision_calls=|all_postings)' "$d/$name.log"
  cmp "$d/ref/parse.u64" "$d/$name/parse.u64"; cmp "$d/ref/phrases.ref" "$d/$name/phrases.ref"
done
cmp "$d/normal/lists" "$d/forced/lists"
python3 - "$d" <<'PY'
from pathlib import Path
import re,struct,sys
p=Path(sys.argv[1]); text=(p/'raw').read_bytes(); refs=(p/'forced/phrases.ref').read_bytes(); last=None
for pos,stride,count in struct.iter_unpack('<QQQ',refs):
    word=text[pos:pos+stride+(0 if pos+stride==len(text) else 8)]
    if last and last[0][:16]==word[:16] and last[0]<word and last[1]>pos:break
    last=word,pos
else:raise AssertionError('no lexical inversion against first-seen hash rank at byte 17+')
log=(p/'forced.log').read_text()
for field in ['collision_pairs','merge_collision_calls','lexical_rank_inversions']:
    assert int(re.search(field+r'=(\d+)',log)[1])>0
print('forced same hash, same 16-byte prefix, lexical order opposite rank: PASS')
PY
