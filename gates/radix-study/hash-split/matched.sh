#!/usr/bin/env bash
set -euo pipefail
: "${S:?private root-disk scratch}" "${L:?logs}"
D=gates/radix-study/hash-split
python3 -B "$D/fused_lists.py" "$S/fused-lists.cpp"
c++ -O3 -std=c++20 -fopenmp -Ixsa/runtime/pfp "$S/fused-lists.cpp" -o "$S/fused-lists"
mkdir "$S/fused-native"
systemd-run --quiet --user --wait --pipe --collect -p MemoryMax=52G -p MemorySwapMax=0 -p RuntimeMaxSec=360 \
 taskset -c 48-63 env OMP_WAIT_POLICY=PASSIVE MALLOC_ARENA_MAX=2 /usr/bin/time -f 'matched_three_to_sync_sec=%e' bash -ec '
   /usr/bin/time -f "matched_parser_sec=%e" "$1/fused-lists" "$1/raw" "$1/fused-native" 8 17179869184 51539607552
   /usr/bin/time -f "tape_ref_sync_sec=%e" sync -d "$1/fused-native/parse.u64" "$1/fused-native/phrases.ref"
   /usr/bin/time -f "list_sync_sec=%e" sync -d "$1/fused-native/lists"' _ "$S" > "$L/fused-native.log" 2>&1
(cd "$S"; for f in parse.u64 phrases.ref lists; do
  cmp "fused-native/$f" "fused/$f"; echo "cmp fused-native/$f golden-derived/$f: PASS"
  for label in full64 full64-cold; do cmp "$label/$f" "fused-native/$f"; echo "cmp $label/$f fused-native/$f: PASS"; done
done) > "$L/fused-native.cmp"
(cd "$S"; sha256sum raw fused-native/{parse.u64,phrases.ref,lists}) > "$L/final-sha256.log"
grep -q '^178f411b196e6741c473b4bbf442086bc64e8c4ae102359fc3c0e3f17a12085d  raw$' "$L/final-sha256.log"
