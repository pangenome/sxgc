#!/usr/bin/env bash
# Requires the checked full64-race output and a product parse in $S/fused.
# Run under outer timeout and taskset. A single failed comparison stops the series.
set -euo pipefail
: "${S:?private scratch}" "${L:?log destination}"
D=gates/radix-study/hash-split
unit(){ local cap=$1; shift; systemd-run --quiet --user --wait --pipe --collect --working-directory="$PWD" -p MemoryMax="$cap" -p MemorySwapMax=0 -p RuntimeMaxSec=480 taskset -c 48-63 env S="$S" OMP_WAIT_POLICY=PASSIVE MALLOC_ARENA_MAX=2 "$@"; }
grep -q 'banked tape + lexical refs and complete postings: PASS' "$L/full64-race.sha256"
winner=$(sed -n 's/^winner=//p' "$L/full64-race.log"); [[ $winner =~ ^(thin|fastga|ips4o)$ ]]
unit 4G "$D/smoke.sh" > "$L/smoke-wide.log" 2>&1
unit 52G /usr/bin/time -v "$S/postings" "$S/fused" 10000000000 > "$L/fused-postings.log" 2>&1
compare(){ local label=$1; (cd "$S"; for file in parse.u64 phrases.ref lists; do cmp "fused/$file" "$label/$file"; echo "cmp fused/$file $label/$file: PASS"; done) > "$L/$label.cmp"; }
compare full64-race
for bits in 64 32; do
  "$D/run.sh" "$bits" "$winner" "full$bits"
  compare "full$bits"
done
mkdir "$S/cold-small"
unit 8G "$S/cold" prepare "$S/raw" "$S/cold-small" > "$L/cold-prepare.log" 2>&1
unit 80M "$S/cold" sort "$S/raw" "$S/cold-small" > "$L/cold-A.log" 2>&1
