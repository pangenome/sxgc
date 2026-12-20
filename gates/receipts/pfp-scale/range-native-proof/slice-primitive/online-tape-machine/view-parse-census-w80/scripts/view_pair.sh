#!/bin/bash
# W80 paired View census bench: alternates base and final from_parse on the same columns.
set -euo pipefail
SCALE=$1 RAW=$2 COLS=$3 TEAM=$4 OUT=$5
ROOT=/mnt/nvme1n1/erikg/w80
for tag in base final final base; do
  bin=/tmp/w80/bin/view_census_${tag}
  [ "$tag" = final ] && bin=/tmp/w80/bin/view_census_final
  [ "$tag" = base ] && bin=/tmp/w80/bin/view_census_base
  d=$ROOT/scratch/view_${SCALE}_${tag}_$$
  rm -rf "$d"; mkdir -p "$d"
  {
    echo "scale=$SCALE tag=$tag bin=$bin sha=$(sha256sum "$bin" | cut -d' ' -f1) team=$TEAM load_before=$(cat /proc/loadavg)"
    taskset -c 0-31 nice -n 5 /usr/bin/time -v -o "$OUT.$SCALE.$tag.$$.time" "$bin" "$RAW" "$COLS" "$d" "$TEAM" 68719476736 2>&1
    echo "scale=$SCALE tag=$tag load_after=$(cat /proc/loadavg)"
  } | tee -a "$OUT"
  rm -rf "$d"
  echo "--- $(grep -E 'Elapsed|User time|System time|Percent of CPU|Maximum resident' "$OUT.$SCALE.$tag.$$.time" | tr '\n' ' ')" | tee -a "$OUT"
done
