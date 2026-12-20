#!/bin/bash
# usage: run_stage.sh TAG SCALE STAGE CMD...
set -u
TAG=$1; SCALE=$2; STAGE=$3; shift 3
OUT=/tmp/w90/logs/${SCALE}-${TAG}-${STAGE}
echo "tag=$TAG scale=$SCALE stage=$STAGE load_before=$(cat /proc/loadavg)" > $OUT.log
/usr/bin/time -v -o $OUT.time "$@" >> $OUT.log 2>&1
rc=$?
echo "rc=$rc load_after=$(cat /proc/loadavg)" >> $OUT.log
echo "=== $SCALE $TAG $STAGE rc=$rc"
grep -E "Elapsed|User time|System time|Percent of CPU|Maximum resident set size" $OUT.time
grep -E "PFP_PARSE|PFP_ID_PARSE|PFP_LIFT_TIME|PFP_VOCAB|PFP_GATHER|XSA_SHAPE" $OUT.log | sed 's/^/  /'
