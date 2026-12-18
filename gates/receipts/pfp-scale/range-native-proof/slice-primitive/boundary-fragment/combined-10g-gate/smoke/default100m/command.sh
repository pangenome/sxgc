#!/bin/bash
set -euo pipefail
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1
exec /usr/bin/time -v -o /mnt/nvme1n1/erikg/w23/smoke/default100m/time.txt \
  /tmp/w23-target-default/release/xsa build /tmp/raw100 \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  -T /mnt/nvme1n1/erikg/w23/smoke/default100m/work \
  -o /mnt/nvme1n1/erikg/w23/smoke/default100m/index
