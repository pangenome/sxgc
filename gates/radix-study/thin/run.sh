#!/usr/bin/env bash
# One study step in its own cgroup and a timeout; input/output files live only in $S.
set -euo pipefail
: "${S:?private root-disk scratch}"
[[ $S == /tmp/* && $(stat -c %u "$S") == "$UID" ]]
data=$1 op=$2 regime=$3; shift 3
if [[ $regime == cold ]]; then cap=80M; else cap=16G; fi
case $op in
 split) bin=thin-sort;cap=8G;;
 replay) bin=thin-replay;;
 permute|permute-a) bin=thin-permute;;
 control40|sort16|sort24) bin=thin-sort;;
 gather|probe|fallback) bin=thin-reunion
   if [[ $regime == ram && $op != fallback ]]; then cap=24G; fi;;
 *) exit 2;;
esac
limit=${THIN_LIMIT:-470}
timeout $((limit+10)) systemd-run --quiet --user --pipe --wait --collect -p MemoryMax="$cap" -p MemorySwapMax=0 -p RuntimeMaxSec="$limit" \
  taskset -c 48-63 env OMP_WAIT_POLICY=PASSIVE MALLOC_ARENA_MAX=2 "$S/$bin" "$S/$data" "$op" "$regime" "$@"
