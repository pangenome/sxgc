#!/bin/bash
set -eu
R=/home/erikg/worktrees/sxgc/pi-worktree-ac1f9c1e-5808-464c-9655-4ce917ba9e77-s0-0/gates/receipts/pfp-scale/wires-marker-credit-w115
W=/mnt/nvme1n1/erikg/w115
mkdir -p "$R/logs/default" "$R/logs/wires-1g"
for fam in 100m 1g 10g; do
  for side in base cand; do
    d=$W/$side-$fam; o=$R/logs/default/$side-$fam
    mkdir -p "$o/range-fragment-logs"
    for f in time.txt load-before.txt load-after.txt rc.txt index.sha256 index-size.txt cmp-rc.txt cmp.txt scratch-bytes.txt stderr.log; do
      [ -f "$d/$f" ] && cp "$d/$f" "$o/"
    done
    rf=$(ls -d $d/scratch/.xsa-pfp-*/range-fragment-work/range-fragment | head -1)
    cp "$rf/logs/stages.stderr" "$o/range-fragment-logs/"
    [ -f "$rf/logs/fold.stderr" ] && cp "$rf/logs/fold.stderr" "$o/range-fragment-logs/"
    [ -f "$rf/logs/assemble.stderr" ] && cp "$rf/logs/assemble.stderr" "$o/range-fragment-logs/"
    cp "$d/stderr.log" "$o/full-stderr.log"
  done
done
for side in base cand; do
  d=$W/$side-wires-1g; o=$R/logs/wires-1g/$side
  mkdir -p "$o"
  for f in time.txt load-before.txt load-after.txt rc.txt index.sha256 scratch-bytes.txt stages.stderr out.log; do
    [ -f "$d/$f" ] && cp "$d/$f" "$o/"
  done
  cp "$d/range-fragment/logs/stages.stderr" "$o/helper-stages.stderr" 2>/dev/null || true
done
echo COPIED
