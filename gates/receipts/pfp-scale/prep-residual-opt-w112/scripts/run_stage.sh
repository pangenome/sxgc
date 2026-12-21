#!/bin/bash
# usage: run_stage.sh LOG TAG CMD...
set -u
LOG=$1; TAG=$2; shift 2
echo "tag=$TAG load_before=$(cat /proc/loadavg) cmd=$*" > "$LOG"
/usr/bin/time -v -o "$LOG.time" "$@" >> "$LOG" 2>&1
rc=$?
echo "rc=$rc load_after=$(cat /proc/loadavg)" >> "$LOG"
echo "=== $TAG rc=$rc"
grep -E 'Elapsed|User time|System time|Percent of CPU|Maximum resident set size|File system inputs|File system outputs' "$LOG.time"
grep -E 'PFP_PARSE|PFP_ID_PARSE|PFP_LIFT_TIME|PFP_LIFT lower|PFP_VOCAB|PFP_GATHER|XSA_SHAPE|PFP_CENSUS' "$LOG" | sed 's/^/  /'
