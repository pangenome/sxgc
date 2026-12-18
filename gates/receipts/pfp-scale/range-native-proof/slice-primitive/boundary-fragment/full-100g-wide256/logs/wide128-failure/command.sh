#!/bin/bash
set -euo pipefail
cd /home/erikg/worktrees/sxgc/pi-worktree-672fd1f5-ceda-4b02-b5a6-283bdb6fe3e0-s0-0
W=/mnt/nvme1n1/erikg/w44/100g-wide128
echo $$ > $W/logs/wrapper.pid
expr $(date +%s) > $W/logs/start-epoch.txt
date -u +%Y-%m-%dT%H:%M:%SZ > $W/logs/start-utc-arm.txt
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1
unset ONE_EXPANSION_FUSED_OVERSIZE ONE_EXPANSION_FUSED_MULTIRANGE || true
set +e
taskset -c 0-127 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w44-target-gated/release/xsa build --pfp /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme2n1/erikg/m5-100g/columns \
  --range-native-work $W/work \
  --range-native-fragments --range-native-groups 512 --range-native-workers 128 \
  --range-native-expand-lanes 128 --range-native-target 100000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha 312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542 \
  --expected-size 69146841904 \
  -o $W/out/index \
  > $W/logs/arm-stdout.log 2> $W/logs/arm-stderr.log &
child=$!
echo $child > $W/logs/time-taskset.pid
wait $child
rc=$?
echo $rc > $W/logs/arm-rc.txt
date -u +%Y-%m-%dT%H:%M:%SZ > $W/logs/end-utc-arm.txt
expr $(date +%s) > $W/logs/end-epoch.txt
exit $rc
