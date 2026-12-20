#!/bin/bash
# W80 parse bench helper: run pfp_parse and record wall/CPU/RSS/load/column hashes.
# usage: run_parse.sh BIN RAW WORKERS MEM CAP TAG CPUS [KEEP]
set -euo pipefail
BIN=$1 RAW=$2 WORKERS=$3 MEM=$4 CAP=$5 TAG=$6 CPUS=$7 KEEP=${8:-0}
ROOT=/mnt/nvme1n1/erikg/w80/parse
DIR=$ROOT/$TAG
LOG=/tmp/w80/logs/parse-$TAG
rm -rf "$DIR"; mkdir -p "$DIR"
{
  echo "tag=$TAG bin=$BIN sha=$(sha256sum "$BIN" | cut -d' ' -f1) raw=$RAW workers=$WORKERS mem=$MEM cap=$CAP cpus=$CPUS"
  echo "load_before $(cat /proc/loadavg)"
  taskset -c "$CPUS" nice -n 5 /usr/bin/time -v -o "$LOG.time" "$BIN" "$RAW" "$DIR" "$WORKERS" "$MEM" "$CAP" 2> "$LOG.err"
  rc=$?
  echo "rc=$rc"
  echo "load_after $(cat /proc/loadavg)"
  for f in parse.u64 typemeta histogram; do
    [ -f "$DIR/$f" ] && echo "$f $(stat -c%s "$DIR/$f") $(sha256sum "$DIR/$f" | cut -d' ' -f1)"
  done
} > "$LOG.out" 2>&1
cat "$LOG.out"
grep -E 'Elapsed|User time|System time|Percent of CPU|Maximum resident|Major|Minor|Voluntary' "$LOG.time" || true
grep -E 'PFP_PARSE|PFP_ID_PARSE|PFP_GATHER' "$LOG.err" || true
if [ "$KEEP" != 1 ]; then rm -rf "$DIR"; fi
