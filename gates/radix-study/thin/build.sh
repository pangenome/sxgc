#!/usr/bin/env bash
set -euo pipefail
: "${S:?private root-disk scratch}"
D=gates/radix-study/thin
python3 - "$S" <<'PY'
# Specialize only record/key access and depth, keeping all cycle/task decisions matched.
from pathlib import Path
from hashlib import sha256
import sys
src=Path("xsa/runtime/pfp/naming_radix.hpp").read_bytes()
assert sha256(src).hexdigest()=="91c4b5af368dd6f2351622687761cc38c221e397b476f3ef8240ae83732d1ae9"
s=src.decode().split("class NamingRadix {",1)[1].split("\n};",1)[0]
for a,b in [("Occ", "T"), ("NamingRadix(", "ThinRadix("), ("Prefix::before", "before"), ("x.k2", "second(x)"), ("first.k2", "second(first)"), ("depth==16", "depth==key_bytes")]:
    assert a in s
    s=s.replace(a,b)
Path(sys.argv[1],"thin_radix.hpp").write_text("template<class T> class ThinRadix {\nstatic constexpr unsigned key_bytes=sizeof(T)-sizeof(U);"+s+"\n};\n")
PY
flags=(-std=c++20 -O3 -fopenmp -I"$S")
c++ "${flags[@]}" "$D/sort.cpp" -o "$S/thin-sort"
c++ "${flags[@]}" "$D/reunion.cpp" -o "$S/thin-reunion"
c++ "${flags[@]}" "$D/permute.cpp" -o "$S/thin-permute"
c++ "${flags[@]}" "$D/replay.cpp" -o "$S/thin-replay"
