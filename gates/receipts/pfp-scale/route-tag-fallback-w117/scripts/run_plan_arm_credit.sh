#!/bin/bash
# usage: run_plan_arm_credit.sh TAG CREDIT HELPER RAW COLUMNS TEAM GRANT CAP RANGES TARGET WORKDIR CPUS
set -u
TAG=$1; CREDIT=$2; H=$3; RAW=$4; COL=$5; TEAM=$6; GRANT=$7; CAP=$8; RANGES=$9; TARGET=${10}; W=${11}; CPUS=${12}
rm -rf "$W"; mkdir -p "$W"; cd "$W"
uptime > load-before.txt
/usr/bin/time -v -o time.txt env -i PATH=/usr/bin:/bin HOME=/home/erikg PFP_ROUTE_CREDIT="$CREDIT" taskset -c "$CPUS" nice -n 10 \
  "$H" plan-native "$RAW" "$COL" "$TEAM" "$GRANT" "$CAP" "$RANGES" "$TARGET" plan.txt \
  > stdout.log 2> stderr.log
echo "rc=$? tag=$TAG credit=$CREDIT" > rc.txt
sha256sum plan.txt > plan.sha256 2>/dev/null || true
uptime > load-after.txt
