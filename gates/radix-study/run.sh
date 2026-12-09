#!/usr/bin/env bash
# Run one arm on a unique fresh work inode. S is private study scratch on /tmp.
set -euo pipefail
: "${S:?private /tmp scratch directory required}"
test "$(stat -c %u "$S")" = "$UID"
data=$1 mode=$2 cap=$3 budget=$4 j=$5 label=$6
log=$S/$label.log
work=$(mktemp -d "$S/arm.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
A=$work/A
if [[ $mode == ram-* ]]; then A=$S/$data/seed; else cp --reflink=never "$S/$data/seed" "$A"; fi
# All cp dirty data is synced and evicted by the harness before measurement.
timeout 700 iostat -d -x -y -t nvme0n1 1 > "$S/$label.iostat" & monitor=$!
unit=radixstudy-${work##*/}
trap 'kill "$monitor" 2>/dev/null || :; systemctl --user stop "$unit.service" 2>/dev/null || :; rm -rf -- "$work"' EXIT
timeout 680 systemd-run --unit="$unit" --quiet --user --pipe --wait --collect -p "MemoryMax=$cap" -p MemorySwapMax=0 -p AllowedCPUs=48-63 -p RuntimeMaxSec=650 \
    taskset -c 48-63 env OMP_WAIT_POLICY=PASSIVE MALLOC_ARENA_MAX=2 "$S/study" "$mode" "$S/$data" "$A" "$work/B" "$j" "$budget" nvme0n1 > "$log"
cat "$log"
