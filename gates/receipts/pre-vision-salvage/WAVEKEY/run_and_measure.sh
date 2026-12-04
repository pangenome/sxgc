#!/bin/bash
# run_and_measure - run a command, sample /proc/<pid>/io to the last instant, and
# journal a receipt with the denominators that make a rate a rate.
#
#   run_and_measure TAG OUTFILE CMD...
#
# NO TIMEOUT IS EVER APPLIED. A run ends when the binary exits. A run without
# SS_DONE in its log is VOID, not a result, and the receipt says so.
set -u
TAG=$1; OUT=$2; shift 2
: > "$OUT.io"
"$@" > "$OUT.log" 2>&1 &
pid=$!
t0=$(date +%s.%N)
while kill -0 "$pid" 2>/dev/null; do
    if [ -r "/proc/$pid/io" ]; then cp "/proc/$pid/io" "$OUT.io.tmp" 2>/dev/null; fi
    sleep 0.2
done
wait "$pid"; rc=$?
t1=$(date +%s.%N)
[ -s "$OUT.io.tmp" ] && mv "$OUT.io.tmp" "$OUT.io"
wall=$(awk -v a="$t0" -v b="$t1" 'BEGIN{printf "%.2f", b-a}')
rb=$(awk '/^read_bytes:/{print $2}' "$OUT.io" 2>/dev/null); rb=${rb:-0}
rc_=$(awk '/^rchar:/{print $2}' "$OUT.io" 2>/dev/null); rc_=${rc_:-0}
done_=$(grep -c '^SS_DONE' "$OUT.log" 2>/dev/null || true); done_=${done_:-0}
n=$(grep -o 'SS_DONE n=[0-9]*' "$OUT.log" | head -1 | cut -d= -f2); n=${n:-0}
bands=$(grep -c '^SS_BAND ' "$OUT.log" 2>/dev/null || true); bands=${bands:-0}
waves=$(grep -o 'SS_DONE n=[0-9]* waves=[0-9]*' "$OUT.log" | head -1 | sed 's/.*waves=//'); waves=${waves:-0}
sha_sa=$( [ -s "${OUT}.sa" ] && sha256sum "${OUT}.sa" | cut -c1-16 || echo none)
sha_lcp=$( [ -s "${OUT}.lcp" ] && sha256sum "${OUT}.lcp" | cut -c1-16 || echo none)
awk -v tag="$TAG" -v rc="$rc" -v w="$wall" -v rb="$rb" -v rc2="$rc_" -v n="$n" \
    -v bands="$bands" -v waves="$waves" -v done_="$done_" -v sa="$sha_sa" -v lcp="$sha_lcp" 'BEGIN{
  printf "%s rc=%d completed=%d wall=%ss bands_completed=%d rows_completed=%d waves=%d read_bytes=%d rchar=%d read_bytes_per_row=%.4f rchar_per_row=%.4f sa=%s lcp=%s\n",
         tag, rc, done_, w, bands, n, waves, rb, rc2, (n?rb/n:0), (n?rc2/n:0), sa, lcp }'
exit $rc
