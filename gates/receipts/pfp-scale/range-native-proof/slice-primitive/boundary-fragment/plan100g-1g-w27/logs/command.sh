#!/bin/bash
set -euo pipefail
cd /home/erikg/worktrees/sxgc/pi-worktree-462ab37b-96a5-4ed1-9085-7f1e183062b5-s0-0
export PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1
exec python3 -B gates/pfp_plan_ladder.py \
  --xsa /tmp/w31-target-gated/release/xsa \
  --raw /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --columns /mnt/nvme2n1/erikg/m5-100g/columns \
  --outdir /mnt/nvme1n1/erikg/w31/plan100g-1g \
  --label plan100g-w27paged --groups 512 --workers 64 --lanes 64 \
  --target 100000000 --grants 1G --cpus 0-63 --sample 15
