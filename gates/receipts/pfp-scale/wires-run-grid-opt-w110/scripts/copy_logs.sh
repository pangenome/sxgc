#!/bin/bash
set -u
ROOT=/home/erikg/worktrees/sxgc/pi-worktree-636e86c0-c17d-4ff6-a129-a62cee3e1d4b-s0-0
R=$ROOT/gates/receipts/pfp-scale/wires-run-grid-opt-w110
W=/mnt/nvme1n1/erikg/w110
copy_default() {
  src=$1; dst=$2
  [ -d "$src" ] || return
  mkdir -p "$dst/range-fragment-logs"
  for f in time.txt load-before.txt load-after.txt index.sha256 index-size.txt cmp-rc.txt scratch-bytes.txt stderr.log stdout.log rc.txt free-before.txt free-after.txt df-before.txt df-after.txt; do
    [ -f "$src/$f" ] && cp "$src/$f" "$dst/$f"
  done
  rf=$(ls -d "$src"/scratch/.xsa-pfp-*/range-fragment-work/range-fragment 2>/dev/null | head -1)
  if [ -n "${rf:-}" ]; then
    for f in stages.stderr stages.stdout fold.stderr fold.stdout assemble.stderr assemble.stdout; do
      [ -f "$rf/logs/$f" ] && cp "$rf/logs/$f" "$dst/range-fragment-logs/$f"
    done
  fi
}
copy_wires() {
  src=$1; dst=$2
  [ -d "$src" ] || return
  mkdir -p "$dst"
  for f in time.txt load-before.txt load-after.txt out.log rc.txt stages.stderr index.sha256 scratch-bytes.txt; do
    [ -f "$src/$f" ] && cp "$src/$f" "$dst/$f"
  done
  rf="$src/range-fragment"
  if [ -d "$rf" ]; then
    mkdir -p "$dst/range-fragment-logs"
    for f in stages.stderr stages.stdout fold.stderr fold.stdout assemble.stderr assemble.stdout; do
      [ -f "$rf/logs/$f" ] && cp "$rf/logs/$f" "$dst/range-fragment-logs/$f"
    done
  fi
}
for fam in 100m 1g 10g; do
  copy_default "$W/base-$fam" "$R/logs/default/base-$fam"
  copy_default "$W/cand-$fam" "$R/logs/default/cand-$fam"
done
for s in "" "-b"; do
  copy_wires "$W/base-wires-1g$s" "$R/logs/wires-1g/base$s"
  copy_wires "$W/cand-wires-1g$s" "$R/logs/wires-1g/cand$s"
done
echo COPIED
