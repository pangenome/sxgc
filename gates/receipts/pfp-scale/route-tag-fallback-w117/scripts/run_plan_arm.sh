#!/bin/bash
# usage: run_plan_arm.sh TAG HELPER RAW COLUMNS TEAM GRANT CAP RANGES TARGET WORKDIR CPUS
set -u
TAG=$1; H=$2; RAW=$3; COL=$4; TEAM=$5; GRANT=$6; CAP=$7; RANGES=$8; TARGET=$9; W=${10}; CPUS=${11}
rm -rf "$W"; mkdir -p "$W"; cd "$W"
uptime > load-before.txt
/usr/bin/time -v -o time.txt env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c "$CPUS" nice -n 10 \
  "$H" plan-native "$RAW" "$COL" "$TEAM" "$GRANT" "$CAP" "$RANGES" "$TARGET" plan.txt \
  > stdout.log 2> stderr.log
echo "rc=$? tag=$TAG" > rc.txt
sha256sum plan.txt > plan.sha256 2>/dev/null || true
uptime > load-after.txt
