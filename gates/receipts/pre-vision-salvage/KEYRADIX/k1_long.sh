#!/bin/bash
# K1: the 100 GB pile head, BOTH arms, NO TIMEOUT, detached, polled from its logs.
# Resumable and idempotent: an arm whose out.sa + out.lcp already both exist and
# whose out.sha256 sidecar exists is not re-run. Each arm's receipt names its own
# completion (SS_DONE present), so a run that did not finish can never be read as
# an identity result.
set -u
WORK=${WORK:-/mnt/nvme2n1/erikg/KEYRADIX}
cd "$WORK"
P100=/mnt/nvme2n1/erikg/pile-head100.txt
R=$WORK/k1_long.receipt
: > "$R"
echo "K1_POLICY timeout=none corpus=$P100 corpus_bytes=$(stat -c %s $P100) flags=--threads 24 --budget-bytes 48000000000 --scratch-budget-bytes 60000000000 --memory-gb 48 --scratch-cap-gb 60" >> "$R"
arm() { # tag bin
  local tag=$1 bin=$2 d=$WORK/k1_$1
  if [ -s "$d/out.sa" ] && [ -s "$d/out.lcp" ] && grep -q SS_DONE "$d/run.log" 2>/dev/null; then
    echo "K1 tag=$tag SKIP already-complete" >> "$R"; return
  fi
  rm -rf "$d"; mkdir -p "$d/scratch"
  local t0; t0=$(date +%s)
  setsid "$bin" --corpus "$P100" --out "$d/out.sa" --lcp-out "$d/out.lcp" \
      --scratch "$d/scratch" --threads 24 --budget-bytes 48000000000 \
      --scratch-budget-bytes 60000000000 --memory-gb 48 --scratch-cap-gb 60 \
      > "$d/run.log" 2>&1
  local rc=$? wall=$(( $(date +%s) - t0 ))
  local rows bands sa lcp done_line
  rows=$(grep -o 'SS_BAND band=[0-9]* rows=[0-9]*' "$d/run.log" | sed 's/.*rows=//' | awk '{s+=$1} END{printf "%d",s+0}')
  bands=$(grep -c 'SS_BAND band=' "$d/run.log")
  done_line=$(grep -o 'SS_DONE.*' "$d/run.log" | tail -1)
  if [ "$rc" -ne 0 ] || [ -z "$done_line" ]; then
    echo "K1 tag=$tag VOID rc=$rc wall=${wall}s bands_completed=$bands rows_completed=$rows" >> "$R"; return
  fi
  sa=$(sha256sum "$d/out.sa" | cut -d' ' -f1); lcp=$(sha256sum "$d/out.lcp" | cut -d' ' -f1)
  echo "K1 tag=$tag completed=1 wall=${wall}s bands_compared=$bands rows=$rows sa=$sa lcp=$lcp $done_line" >> "$R"
}
arm new  "$WORK/stage/scatter_sort"
arm base "$WORK/stage/base_scatter_sort"
sa_n=$(grep "K1 tag=new" "$R" | sed -n 's/.* sa=\([0-9a-f]*\).*/\1/p')
sa_b=$(grep "K1 tag=base" "$R" | sed -n 's/.* sa=\([0-9a-f]*\).*/\1/p')
lc_n=$(grep "K1 tag=new" "$R" | sed -n 's/.* lcp=\([0-9a-f]*\).*/\1/p')
lc_b=$(grep "K1 tag=base" "$R" | sed -n 's/.* lcp=\([0-9a-f]*\).*/\1/p')
echo "K1_VERDICT sa_equal=$([ -n "$sa_n" ] && [ "$sa_n" = "$sa_b" ] && echo 1 || echo 0) lcp_equal=$([ -n "$lc_n" ] && [ "$lc_n" = "$lc_b" ] && echo 1 || echo 0)" >> "$R"
if [ -n "$sa_n" ] && [ -n "$sa_b" ] && [ "$sa_n" != "$sa_b" ]; then
  off=$(cmp "$WORK/k1_new/out.sa" "$WORK/k1_base/out.sa" 2>/dev/null | sed -n 's/.*byte \([0-9]*\).*/\1/p' | head -1)
  echo "K1_FIRST_DIFF byte=${off:-unknown} rank=$(( (${off:-48} - 48) / 8 ))" >> "$R"
fi
echo K1LONG_DONE >> "$R"
