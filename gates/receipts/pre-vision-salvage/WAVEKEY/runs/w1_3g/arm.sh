#!/bin/bash
# W1 arm: cold-cache, no timeout, SS_DONE required, denominators in the receipt
W=/mnt/nvme2n1/erikg/WAVEKEY; C=/mnt/nvme2n1/erikg/KEYRADIX/c3g.txt; d=/mnt/nvme2n1/erikg/WAVEKEY/runs/w1_3g
arm=$1; bin=$2; shift 2
/mnt/nvme2n1/erikg/WAVEKEY/stage/fadv $C || exit 9
/usr/bin/time -f 'ARM_TIME wall_s=%e maxrss_kb=%M' -o $d/$arm.time $bin --corpus $C --out $d/$arm/x.sa --lcp-out $d/$arm/x.lcp    --scratch $d/$arm/scratch --threads 24 --budget-bytes 24000000000 --scratch-budget-bytes 20000000000    --memory-gb 48 --scratch-cap-gb 20 "$@" > $d/$arm.log 2>&1
echo "ARM=$arm rc=$? $(grep -oE 'total_s=[0-9.]+' $d/$arm.log|tail -1) $(grep -hE '^SS_IO' $d/$arm.log) $(cat $d/$arm.time) bands=$(grep -c '^SS_BAND ' $d/$arm.log) ss_done=$(grep -cE '^SS_DONE' $d/$arm.log)"
