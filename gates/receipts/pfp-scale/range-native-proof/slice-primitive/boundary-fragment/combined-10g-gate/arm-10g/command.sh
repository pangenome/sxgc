#!/bin/bash
set -euo pipefail
cd /home/erikg/worktrees/sxgc/pi-worktree-63972c73-435b-4329-a6aa-6e5b18f0b445-s0-0
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1
exec taskset -c 0-63 /usr/bin/time -v -o /mnt/nvme1n1/erikg/w23/10g-combined/time.txt \
  /tmp/w23-target-gated/release/xsa build --pfp /mnt/nvme2n1/erikg/pf-10gb.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns \
  --range-native-work /mnt/nvme1n1/erikg/w23/10g-combined/work \
  --range-native-fragments --range-native-groups 64 --range-native-workers 32 \
  --range-native-expand-lanes 32 --range-native-target 50000000 \
  --range-native-grant 4294967296 --range-native-cap 4294967296 \
  --expected-sha 5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7 \
  --expected-size 7780454408
