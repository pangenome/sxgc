#!/bin/bash
# usage: run_plan_pair_1g.sh TAG BIN  (Route-only plan-native arm, pinned 40 CPUs)
TAG=$1; BIN=$2
W=/tmp/w111/plan1g-pin/$TAG; rm -rf $W; mkdir -p $W
uptime > $W/load-before.txt
cd /tmp
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-39 nice -n 10 /usr/bin/time -v -o $W/time.txt \
  $BIN plan-native /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  /mnt/nvme1n1/erikg/w106/full/cand-1g/scratch/.xsa-pfp-88afe00515761d2a/columns \
  160 1073741824 1073741824 142 10000006 $W/plan.txt > $W/stdout.log 2> $W/stderr.log
echo "rc=$? plan=$(sha256sum $W/plan.txt | cut -c1-16)" > $W/result.txt
uptime > $W/load-after.txt
