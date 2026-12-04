#!/bin/bash
# run_sampled TAG OUT CMD... : run and sample /proc/<pid>/io every 20 ms, keeping
# the last sample (both counters are monotonic, so the last sample is a lower
# bound that converges to the final value within one sampling period).
set -u
TAG=$1; OUT=$2; shift 2
"$@" > "$OUT.log" 2>&1 & pid=$!
: > "$OUT.io"
while kill -0 "$pid" 2>/dev/null; do
  cat "/proc/$pid/io" > "$OUT.io.tmp" 2>/dev/null && mv "$OUT.io.tmp" "$OUT.io"
  sleep 0.02
done
wait "$pid"; rc=$?
rb=$(awk '/^read_bytes:/{print $2}' "$OUT.io"); rb=${rb:-0}
rch=$(awk '/^rchar:/{print $2}' "$OUT.io"); rch=${rch:-0}
n=$(grep -o 'SS_DONE n=[0-9]*' "$OUT.log" | head -1 | cut -d= -f2); n=${n:-0}
bands=$(grep -c '^SS_BAND ' "$OUT.log" || true)
done_=$(grep -c '^SS_DONE' "$OUT.log" || true)
tot=$(grep -oE 'total_s=[0-9.]+' "$OUT.log" | tail -1)
awk -v t="$TAG" -v rc="$rc" -v d="$done_" -v n="$n" -v b="$bands" -v rb="$rb" -v r="$rch" -v tot="$tot" 'BEGIN{
 printf "%s rc=%d completed=%d rows_completed=%d bands_completed=%d read_bytes=%d rchar=%d read_bytes_per_row=%.4f rchar_per_row=%.4f %s\n",
 t, rc, d, n, b, rb, r, (n?rb/n:0), (n?r/n:0), tot}'
exit $rc
