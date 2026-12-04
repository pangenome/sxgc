#!/bin/bash
set -u
BIN=$1; TAG=$2; shift 2
D=/mnt/nvme2n1/erikg/KEYRADIX/$TAG
rm -rf "$D"; mkdir -p "$D/scratch"
/usr/bin/time -f "WALL %e s RSS %M kB INBLOCK %I" setsid timeout --kill-after=10 7200 \
  "$BIN" --corpus /mnt/nvme2n1/erikg/pf-10gb.txt --out "$D/out.sa" \
  --lcp-out "$D/out.lcp" --scratch "$D/scratch" \
  --threads 24 --budget-bytes 48000000000 --scratch-budget-bytes 60000000000 \
  --memory-gb 48 "$@" > "$D/run.log" 2>&1
echo "TAG $TAG rc=$?"
