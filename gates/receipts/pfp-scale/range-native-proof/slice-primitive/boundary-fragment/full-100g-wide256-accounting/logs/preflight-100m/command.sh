#!/bin/bash
set -euo pipefail
W=/mnt/nvme1n1/erikg/w47/preflight/100m
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_PAGED_ROUTE_DIRECTORY=1 PFP_WIDE_LANE_ACCOUNTING=1
unset ONE_EXPANSION_FUSED_OVERSIZE ONE_EXPANSION_FUSED_MULTIRANGE PFP_ROUTE_POOL PFP_ROUTE_CONSTRUCTION_FRONTIER || true
exec taskset -c 0-255 /usr/bin/time -v -o $W/logs/time.txt \
  /tmp/w47-target-gated/release/xsa build --pfp /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  --range-native-internal /tmp/range-summary-100m/columns \
  --range-native-work $W/work \
  --range-native-fragments --range-native-groups 512 --range-native-workers 256 \
  --range-native-expand-lanes 256 --range-native-target 400000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c \
  --expected-size 91598584 \
  -o $W/out/index
