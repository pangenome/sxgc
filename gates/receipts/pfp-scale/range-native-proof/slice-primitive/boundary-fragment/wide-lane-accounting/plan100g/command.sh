#!/bin/bash
set -euo pipefail
cd /home/erikg/worktrees/sxgc/pi-worktree-b67133fe-83bb-4ac2-b04d-9b492c35c71c-s0-0
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 PFP_PARALLEL_ROUTE_REFINE=1
export PFP_ROUTE_LOOKAHEAD=128 PFP_PAGED_ROUTE_DIRECTORY=1 PFP_WIDE_LANE_ACCOUNTING=1
exec python3 -B gates/pfp_plan_ladder.py \
  --xsa /tmp/w46-target-gated/release/xsa \
  --raw /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --columns /mnt/nvme2n1/erikg/m5-100g/columns \
  --outdir gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/wide-lane-accounting/plan100g \
  --label wide100g-w256 --groups 512 --workers 256 --lanes 256 \
  --target 100000000 --grants 1G --cpus 0-255 --sample 30
