#!/bin/bash
# W80 paired parse bench: alternates base and final pfp_parse under the same mask/load.
set -euo pipefail
SCALE=$1 RAW=$2 WORKERS=$3 MEM=$4 CAP=$5 OUT=$6
ROOT=/mnt/nvme1n1/erikg/w80/parse
for tag in base final final base; do
  bin=/tmp/w80/bin/pfp_parse_${tag}
  [ "$tag" = final ] && bin=/tmp/w80/bin/pfp_parse_final
  [ "$tag" = base ] && bin=/tmp/w80/bin/pfp_parse_base
  d=$ROOT/pair_${SCALE}_${tag}_$$
  rm -rf "$d"; mkdir -p "$d"
  {
    echo "scale=$SCALE tag=$tag bin=$bin sha=$(sha256sum "$bin" | cut -d' ' -f1) workers=$WORKERS load_before=$(cat /proc/loadavg)"
    taskset -c ${CPUS} nice -n 5 /usr/bin/time -v -o "$OUT.$SCALE.$tag.$$.time" "$bin" "$RAW" "$d" "$WORKERS" "$MEM" "$CAP" 2> "$OUT.$SCALE.$tag.$$.err"
    rc=$?
    echo "scale=$SCALE tag=$tag rc=$rc load_after=$(cat /proc/loadavg)"
    for f in parse.u64 typemeta histogram; do
      [ -f "$d/$f" ] && echo "scale=$SCALE tag=$tag $f $(stat -c%s "$d/$f") $(sha256sum "$d/$f" | cut -d' ' -f1)"
    done
    grep -E 'PFP_PARSE|PFP_ID_PARSE|PFP_GATHER' "$OUT.$SCALE.$tag.$$.err" || true
    echo "--- $(grep -E 'Elapsed|User time|System time|Percent of CPU|Maximum resident' "$OUT.$SCALE.$tag.$$.time" | tr '\n' ' ')"
  } | tee -a "$OUT"
  rm -rf "$d"
done
