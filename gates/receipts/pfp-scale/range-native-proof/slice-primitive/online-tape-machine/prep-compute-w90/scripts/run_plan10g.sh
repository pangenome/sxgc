#!/bin/bash
# Reproduce W90 10 GB plan pins (plan-only; no full 10 GB product run).
# usage: run_plan10g.sh XSA_BIN d126|a25 WORK_DIR
set -euo pipefail
BIN=$1 NAME=$2 W=$3
case "$NAME" in
  d126) CPUS=0-31; GROUPS=64;  WORKERS=32;  LANES=32;  TARGET=50000000;  GRANT=4294967296; CAP=4294967296 ;;
  a25)  CPUS=0-255; GROUPS=512; WORKERS=256; LANES=256; TARGET=100000000; GRANT=1073741824; CAP=1073741824 ;;
  *) echo "unknown plan $NAME" >&2; exit 2 ;;
esac
RAW=/mnt/nvme2n1/erikg/pf-10gb.txt
MAP=/mnt/nvme2n1/erikg/pilemap100
COLS=/mnt/nvme1n1/erikg/w80/cols10g
rm -rf "$W"; mkdir -p "$W"
cd /tmp
{
  echo "name=$NAME bin=$BIN sha=$(sha256sum "$BIN"|cut -c1-16) load_before=$(cat /proc/loadavg)"
  /usr/bin/time -v -o "$W/time.txt" env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c "$CPUS" \
    "$BIN" build --pfp "$RAW" --docs-map "$MAP" --range-native-internal "$COLS" \
    --range-native-work "$W/work" --range-native-fragments \
    --range-native-groups "$GROUPS" --range-native-workers "$WORKERS" \
    --range-native-expand-lanes "$LANES" --range-native-target "$TARGET" \
    --range-native-grant "$GRANT" --range-native-cap "$CAP" --range-native-plan \
    > "$W/stdout.log" 2> "$W/stderr.log"
  echo "rc=$? load_after=$(cat /proc/loadavg)"
  sha256sum "$W/work/range-fragment/range-plan.txt"
} > "$W.log" 2>&1
