#!/bin/bash
set -euo pipefail
cd /home/erikg/worktrees/sxgc/pi-worktree-63972c73-435b-4329-a6aa-6e5b18f0b445-s0-0
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1
exec taskset -c 0-15 /usr/bin/time -v -o /mnt/nvme1n1/erikg/w23/smoke/rf100m-combined-g4/time.txt \
  /tmp/w23-target-gated/release/xsa build --pfp /tmp/raw100 \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  --range-native-internal /tmp/range-summary-100m/columns \
  --range-native-work /mnt/nvme1n1/erikg/w23/smoke/rf100m-combined-g4/work \
  --range-native-fragments --range-native-groups 4 --range-native-workers 16 \
  --range-native-expand-lanes 16 --range-native-target 1000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c \
  --expected-size 91598584
