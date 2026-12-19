#!/bin/bash
set -euo pipefail
W=/mnt/nvme1n1/erikg/w48/base10g-plan2
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_PAGED_ROUTE_DIRECTORY=1 PFP_WIDE_LANE_ACCOUNTING=1
unset ONE_EXPANSION_FUSED_OVERSIZE ONE_EXPANSION_FUSED_MULTIRANGE PFP_ROUTE_POOL PFP_ROUTE_CONSTRUCTION_FRONTIER PFP_ROUTE_CONSTRUCTION_PAGES PFP_ROUTE_CONSTRUCTION_CREDIT PFP_ROUTE_CONSTRUCTION_WORK_CREDIT || true
exec taskset -c 0-255 /usr/bin/time -v -o $W/time.txt \
  /mnt/nvme1n1/erikg/w48/xsa-w47-base build --pfp /mnt/nvme2n1/erikg/pf-10gb.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns \
  --range-native-work $W/work \
  --range-native-fragments --range-native-groups 512 --range-native-workers 256 \
  --range-native-expand-lanes 256 --range-native-target 100000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --range-native-plan
