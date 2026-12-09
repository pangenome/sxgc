#!/usr/bin/env bash
# From worktree root. Use a fresh private scratch directory, never the prior study's S.
set -euo pipefail
: "${S:?scratch}" "${IPS4O:?pinned checkout}"
pin=1ceaeda624fb098b0be499a26412af1654cdc8e6
[[ $(git -C "$IPS4O" rev-parse HEAD) == "$pin" ]]
[[ -z $(git -C "$IPS4O" status --porcelain -- include LICENSE) ]]
d=gates/radix-study/ips4o
cmp "$IPS4O/LICENSE" "$d/LICENSE.ips4o"
flags=(-std=c++20 -O3 -DNDEBUG -fopenmp -mcx16)
libs=(-ltbb -latomic)
if [[ -n ${TBB_ROOT:-} ]]; then
    flags+=(-I"$TBB_ROOT/usr/include")
    lib=$TBB_ROOT/usr/lib/x86_64-linux-gnu
    libs=(-L"$lib" -Wl,-rpath,"$lib" "${libs[@]}")
fi
c++ "${flags[@]}" -I"$IPS4O/include" "$d/arm.cpp" "${libs[@]}" -o "$S/study"
c++ -std=c++20 -O3 -fopenmp gates/radix-study/prepare.cpp -o "$S/prepare"
python3 "$d/profile_headers.py" "$IPS4O/include" "$S/profile-include"
c++ "${flags[@]}" -DCOUNT_IPS4O -I"$S/profile-include" "$d/arm.cpp" "${libs[@]}" -o "$S/profile"
