#!/bin/bash
# usage: run_wires_arm.sh <xsa> <workdir> <raw> <cols> <map> <pin> <size>
# Force the 512-range all-oversize job-pipeline geometry on the 1 GB fixture
# with prebuilt exact columns (the W105 job-pipeline arm).
set -u
X=$1; W=$2; RAW=$3; COLS=$4; MAP=$5; PIN=$6; SIZE=$7
rm -rf "$W"; mkdir -p "$W"
uptime > "$W/load-before.txt"
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 nice -n 10 \
  /usr/bin/time -v -o "$W/time.txt" \
  "$X" build --pfp "$RAW" --docs-map "$MAP" \
  --range-native-internal "$COLS" --range-native-work "$W" \
  --range-native-fragments --range-native-groups 512 \
  --range-native-workers 256 --range-native-expand-lanes 256 \
  --range-native-target 500000 --range-native-grant 67108864 \
  --range-native-cap 67108864 --range-native-fold-credit 1073741824 \
  --expected-sha "$PIN" --expected-size "$SIZE" \
  > "$W/out.log" 2> "$W/stages.stderr"
echo "rc=$?" > "$W/rc.txt"
uptime > "$W/load-after.txt"
sha256sum "$W/index" > "$W/index.sha256" 2>/dev/null || true
du -sb "$W" > "$W/scratch-bytes.txt" 2>/dev/null || true
echo "tag=$(basename $W) lb=$(sed 's/.*load average: //' "$W/load-before.txt") la=$(sed 's/.*load average: //' "$W/load-after.txt")"
cat "$W/rc.txt"; cat "$W/index.sha256" 2>/dev/null
