#!/bin/bash
set -euo pipefail
W=/mnt/nvme1n1/erikg/w109/100g-default
echo $$ > $W/logs/wrapper.pid
date -u +%Y-%m-%dT%H:%M:%SZ > $W/logs/start-utc-arm.txt
expr $(date +%s) > $W/logs/start-epoch.txt
set +e
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w109-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T $W/scratch \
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
