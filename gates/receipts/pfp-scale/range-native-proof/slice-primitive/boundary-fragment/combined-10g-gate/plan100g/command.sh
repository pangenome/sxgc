#!/bin/bash
set -euo pipefail
cd /home/erikg/worktrees/sxgc/pi-worktree-63972c73-435b-4329-a6aa-6e5b18f0b445-s0-0
export PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1
exec python3 -B gates/pfp_plan_ladder.py \
  --xsa /tmp/w23-target-gated/release/xsa \
  --raw /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --columns /mnt/nvme2n1/erikg/m5-100g/columns \
  --outdir /mnt/nvme1n1/erikg/w23/plan100g \
  --label plan100g-paged --groups 512 --workers 64 --lanes 64 \
  --target 100000000 --grants 4G --cpus 0-63 --sample 15
