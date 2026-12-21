#!/bin/bash
# usage: pair10g.sh TAG BIN
TAG=$1; BIN=$2
W=/mnt/nvme1n1/erikg/w107/pair-$TAG
mkdir -p $W; rm -f $W/plan.txt*
uptime > $W/load-before.txt
cd /tmp
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 nice -n 10 \
  /usr/bin/time -v -o $W/time.txt \
  $BIN plan-native /mnt/nvme2n1/erikg/pf-10gb.txt \
  /mnt/nvme1n1/erikg/w106/full/cand-10g/scratch/.xsa-pfp-d6838cbd65eff853/columns \
  256 1073741824 1073741824 512 100000000 $W/plan.txt > $W/stdout.log 2> $W/stderr.log
echo "rc=$? plan=$(sha256sum $W/plan.txt | cut -c1-16)" > $W/result.txt
uptime > $W/load-after.txt
echo "$TAG $W $(cat $W/result.txt) load: $(sed 's/.*load average: //' $W/load-before.txt) -> $(sed 's/.*load average: //' $W/load-after.txt)"
grep -E "PFP_RADIX_PHASES|PFP_ROUTE_OCCUPANCY" $W/stderr.log | grep -o "root_encode_s=[0-9.]*\|refine_s=[0-9.]*\|refine_decode_s=[0-9.]*\|refine_encode_s=[0-9.]*\|root_encode_cpu_s=[0-9.]*\|root_encode_avg_cores=[0-9.]*\|refine_decode_cpu_s=[0-9.]*\|refine_decode_avg_cores=[0-9.]*\|refine_encode_cpu_s=[0-9.]*\|refine_encode_avg_cores=[0-9.]*\|route_cpu_s=[0-9.]*\|route_wall_s=[0-9.]*\|minflt=[0-9]*" | tr '\n' ' '; echo
