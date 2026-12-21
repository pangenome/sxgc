#!/bin/bash
TAG=$1; BIN=$2
W=/mnt/nvme1n1/erikg/w107/pair1g-$TAG
mkdir -p $W; rm -f $W/plan.txt*
uptime > $W/load-before.txt
cd /tmp
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 nice -n 10 \
  /usr/bin/time -v -o $W/time.txt \
  $BIN plan-native /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  /mnt/nvme1n1/erikg/w106/full/cand-1g/scratch/.xsa-pfp-88afe00515761d2a/columns \
  160 1073741824 1073741824 142 10000006 $W/plan.txt > $W/stdout.log 2> $W/stderr.log
echo "rc=$? plan=$(sha256sum $W/plan.txt | cut -c1-16)" > $W/result.txt
uptime > $W/load-after.txt
echo "$TAG $(cat $W/result.txt) load $(sed 's/.*load average: //' $W/load-before.txt) -> $(sed 's/.*load average: //' $W/load-after.txt)"
grep -E "PFP_RADIX_PHASES|PFP_ROUTE_OCCUPANCY" $W/stderr.log | grep -oE "root_encode_s=[0-9.]*|refine_s=[0-9.]*|refine_decode_s=[0-9.]*|refine_encode_s=[0-9.]*|route_cpu_s=[0-9.]*|root_encode_cpu_s=[0-9.]*|refine_decode_cpu_s=[0-9.]*|refine_encode_cpu_s=[0-9.]*|credit_peak=[0-9]*" | tr '\n' ' '; echo
