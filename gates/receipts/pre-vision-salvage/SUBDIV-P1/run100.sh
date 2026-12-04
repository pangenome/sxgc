#!/usr/bin/env bash
# One 100 GB sorter arm of the position-window gate. No timeouts on the product:
# setsid + a long timeout only so a dead run cannot outlive the harness.
set -euo pipefail
BIN=$1; TAG=$2; BUDGET=$3; CORPUS=${4:-/mnt/nvme2n1/erikg/pile-head100.txt}
ROOT=/mnt/nvme2n1/erikg/SUBDIV-P1
d=$ROOT/runs/$TAG; rm -rf "$d"; mkdir -p "$d/scratch"
t0=$(date +%s)
echo "P1_RUN tag=$TAG bin=$(sha256sum $BIN | cut -d' ' -f1) pos_budget=$BUDGET corpus=$CORPUS bytes=$(stat -c %s $CORPUS) start=$(date -Is)" >&2
setsid timeout --kill-after=10 43200 "$BIN" --corpus "$CORPUS" --out "$d/out.sa" --scratch "$d/scratch" \
  --threads 96 --budget-bytes 51539607552 --memory-gb 96 --scratch-budget-bytes 250000000000 \
  --subdiv-position-budget-bytes "$BUDGET" > "$d/run.log" 2>&1 || { echo "P1_RUN_FAIL tag=$TAG rc=$?" >&2; exit 1; }
t1=$(date +%s); echo $((t1-t0)) > "$d/wall_s"
echo "P1_RUN_DONE tag=$TAG wall_s=$((t1-t0)) sha=$(sha256sum $d/out.sa | cut -d' ' -f1) peak=$(grep -o 'peak_total=[0-9]*' $d/run.log | cut -d= -f2 | sort -n | tail -1) windows=$(grep -c SS_SUBDIV_POSPEAK $d/run.log)" >&2
