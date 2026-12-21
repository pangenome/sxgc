#!/bin/bash
set -euo pipefail
# usage: run_full_arm.sh <xsa> <workdir> <raw> <cols> <map> <groups> <workers> <lanes> <target> <grant> <cap> <fold> <pin> <size>
X=$1; W=$2; RAW=$3; COLS=$4; MAP=$5; G=$6; WK=$7; L=$8; T=$9; GR=${10}; CP=${11}; FC=${12}; PIN=${13}; SIZE=${14}
rm -rf "$W"; mkdir -p "$W"
uptime > "$W/load-before.txt"
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 nice -n 10 /usr/bin/time -v -o "$W/time.txt" \
  "$X" build --pfp "$RAW" --docs-map "$MAP" \
  --range-native-internal "$COLS" --range-native-work "$W" \
  --range-native-fragments --range-native-groups "$G" \
  --range-native-workers "$WK" --range-native-expand-lanes "$L" \
  --range-native-target "$T" --range-native-grant "$GR" \
  --range-native-cap "$CP" --range-native-fold-credit "$FC" \
  --expected-sha "$PIN" --expected-size "$SIZE" \
  > "$W/out.log" 2> "$W/stages.stderr"
echo RC=$? > "$W/rc.txt"
uptime > "$W/load-after.txt"
