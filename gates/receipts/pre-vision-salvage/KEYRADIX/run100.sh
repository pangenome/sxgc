#!/bin/bash
# run100.sh BIN TAG [EXTRA...] - one 100 GB sorter pass, identical flags for both arms
set -u
BIN=$1; TAG=$2; shift 2
D=/mnt/nvme2n1/erikg/KEYRADIX/$TAG
rm -rf "$D"; mkdir -p "$D/scratch"
/usr/bin/time -f "WALL %e s RSS %M kB INBLOCK %I OUBLOCK %O" setsid timeout --kill-after=10 28800 \
  "$BIN" --corpus /mnt/nvme2n1/erikg/pile-head100.txt --out "$D/out.sa" \
  --lcp-out "$D/out.lcp" --scratch "$D/scratch" \
  --threads 24 --budget-bytes 48000000000 --scratch-budget-bytes 60000000000 \
  --memory-gb 48 --scratch-cap-gb 60 "$@" > "$D/run.log" 2>&1
echo "TAG $TAG rc=$?"
