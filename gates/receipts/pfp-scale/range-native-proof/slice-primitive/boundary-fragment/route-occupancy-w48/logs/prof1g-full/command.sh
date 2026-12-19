#!/bin/bash
set -euo pipefail
W=/mnt/nvme1n1/erikg/w48/prof1g-full
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_PAGED_ROUTE_DIRECTORY=1 PFP_WIDE_LANE_ACCOUNTING=1
unset ONE_EXPANSION_FUSED_OVERSIZE ONE_EXPANSION_FUSED_MULTIRANGE PFP_ROUTE_POOL PFP_ROUTE_CONSTRUCTION_FRONTIER PFP_ROUTE_CONSTRUCTION_PAGES PFP_ROUTE_CONSTRUCTION_CREDIT PFP_ROUTE_CONSTRUCTION_WORK_CREDIT || true
exec taskset -c 0-255 /usr/bin/time -v -o $W/time.txt \
  /tmp/w48-target-gated/release/xsa build --pfp /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map \
  --range-native-internal /mnt/nvme2n1/erikg/ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns \
  --range-native-work $W/work \
  --range-native-fragments --range-native-groups 512 --range-native-workers 256 \
  --range-native-expand-lanes 256 --range-native-target 4000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha 5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b \
  --expected-size 846903896 \
  -o $W/out/index
