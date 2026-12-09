#!/usr/bin/env bash
# Run from worktree root; generated code stays in private scratch.
set -euo pipefail
: "${S:?private scratch}" "${FASTGA:?pinned checkout}" "${IPS4O:?pinned checkout}" "${TBB_ROOT:?private TBB packages}"
test "$(git -C "$FASTGA" rev-parse HEAD)" = 178afcbba2f79abc1686e3bd2b8a916969467e83
test "$(git -C "$IPS4O" rev-parse HEAD)" = 1ceaeda624fb098b0be499a26412af1654cdc8e6
test -z "$(git -C "$FASTGA" status --porcelain -- RSDsort.c)$(git -C "$IPS4O" status --porcelain -- include)"
python3 - "$S" <<'PY'
import sys, hashlib, pathlib
base=pathlib.Path("xsa/runtime/pfp/naming_radix.hpp").read_bytes()
assert hashlib.sha256(base).hexdigest()=="91c4b5af368dd6f2351622687761cc38c221e397b476f3ef8240ae83732d1ae9"
s=base.decode().split("class NamingRadix {",1)[1].split("\n};",1)[0]
for a,b in [("Occ","T"),("NamingRadix(","SplitRadix("),("Prefix::before","before<T>"),("x.k1","high(x)"),("x.k2","low(x)"),("first.k1","high(first)"),("first.k2","low(first)")]:
    assert a in s
    s=s.replace(a,b)
pathlib.Path(sys.argv[1],"split_radix.hpp").write_text("template<class T> class SplitRadix {"+s+"\n};\n")
PY
cc -O3 -c "$FASTGA/RSDsort.c" -o "$S/gene.o"
lib="$TBB_ROOT/usr/lib/x86_64-linux-gnu"
D=gates/radix-study/hash-split
flags=(-std=c++20 -O3 -DNDEBUG -fopenmp -mcx16 -I"$S" -I"$IPS4O/include" -I"$TBB_ROOT/usr/include")
libs=("$S/gene.o" -L"$lib" -Wl,-rpath,"$lib" -ltbb -latomic)
c++ "${flags[@]}" "$D/study.cpp" "${libs[@]}" -o "$S/split"
c++ "${flags[@]}" "$D/cold.cpp" "${libs[@]}" -o "$S/cold"
c++ -std=c++20 -O3 -fopenmp "$D/postings.cpp" -o "$S/postings"
c++ -std=c++20 -O3 -fopenmp xsa/runtime/pfp/parse.cpp -o "$S/parse"
