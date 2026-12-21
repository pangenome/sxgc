#!/bin/bash
# usage: run_plan_pair_10g.sh TAG BIN  (Route-only plan-native arm, full 256 CPUs)
TAG=$1; BIN=$2
W=/tmp/w111/plan10g/$TAG; rm -rf $W; mkdir -p $W
uptime > $W/load-before.txt
cd /tmp
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 nice -n 10 /usr/bin/time -v -o $W/time.txt \
  $BIN plan-native /mnt/nvme2n1/erikg/pf-10gb.txt \
  /mnt/nvme1n1/erikg/w106/full/cand-10g/scratch/.xsa-pfp-d6838cbd65eff853/columns \
  256 1073741824 1073741824 512 100000000 $W/plan.txt > $W/stdout.log 2> $W/stderr.log
echo "rc=$? plan=$(sha256sum $W/plan.txt | cut -c1-16)" > $W/result.txt
uptime > $W/load-after.txt
