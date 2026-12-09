#!/usr/bin/env bash
set -euo pipefail
: "${S:?private scratch}" "${L:?log destination}"
D=gates/radix-study/hash-split
winner=$(sed -n 's/^winner=//p' "$L/full64-race.log"); [[ $winner =~ ^(thin|ips4o|fastga)$ ]]
"$D/run.sh" 64 "$winner" full64-cold cold-A
compare(){ local label=$1; (cd "$S"; for f in parse.u64 phrases.ref lists; do cmp "fused/$f" "$label/$f"; echo "cmp fused/$f $label/$f: PASS"; done) > "$L/$label.cmp"; }
compare full64-cold
# The initial product control's 8 GiB workspace spilled its 4.67 GB tails.
# Give the unchanged product enough workspace for RAM tails under the same outer cap.
mkdir "$S/fused-fit"
systemd-run --quiet --user --wait --pipe --collect -p MemoryMax=52G -p MemorySwapMax=0 -p RuntimeMaxSec=400 \
 taskset -c 48-63 env OMP_WAIT_POLICY=PASSIVE MALLOC_ARENA_MAX=2 /usr/bin/time -v bash -ec '
 /usr/bin/time -f "product_to_sync_sec=%e" bash -ec '\''"$1/parse" "$1/raw" "$1/fused-fit" 8 17179869184 51539607552; sync -d "$1/fused-fit/parse.u64" "$1/fused-fit/phrases.ref"'\'' _ "$1"
 /usr/bin/time -f "product_lists_sec=%e" "$1/postings" "$1/fused-fit" 10000000000' _ "$S" > "$L/fused-fit.log" 2>&1
compare fused-fit
"$D/run.sh" 64 race full64-confirm
compare full64-confirm
