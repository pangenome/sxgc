#!/bin/bash
set -euo pipefail
# usage: run_session.sh <bundle> <xsa> <workdir> <raw> <cols> <map> <workers> <grant> <target> <ranges>
B=$1; X=$2; W=$3; RAW=$4; COLS=$5; MAP=$6; WK=$7; GR=$8; TGT=$9; RNG=${10}
rm -rf "$W"; mkdir -p "$W"
uptime > "$W/load-before.txt"
printf 'plan %s\nwires\nquit\n' "$RNG" | env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  XSA_RANGE_FRAGMENT_SESSION=1 RANGE_NATIVE_PLAN_TARGET="$TGT" \
  XSA_RANGE_DIRECT_M1_TMP="$W/direct.tmp" BOUNDARY_M20_SIDEBAND=1 \
  taskset -c 0-255 nice -n 10 \
  /usr/bin/time -v -o "$W/time.txt" \
  "$B/range_fragment" run-native "$RAW" "$COLS" "$MAP" "$WK" "$GR" "$GR" "$WK" \
  "$W/range-plan.txt" "$W/ranges.txt" "$W" "$B/xsa_finish" "$X" \
  > "$W/out.log" 2> "$W/stages.stderr"
echo RC=$? > "$W/rc.txt"
uptime > "$W/load-after.txt"
