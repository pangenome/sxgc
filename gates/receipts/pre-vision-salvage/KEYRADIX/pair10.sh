#!/bin/bash
set -u
cd /mnt/nvme2n1/erikg/KEYRADIX
run_one() {
  local tag=$1 bin=$2
  local d=$PWD/runs/k5_10g_$tag
  rm -rf "$d"; mkdir -p "$d/scratch"
  { /usr/bin/time -f "KEYRADIX_K5_10G_WALL tag=$tag %e s RSS %M kB INBLOCK %I" \
    setsid timeout --kill-after=10 28800 "$bin" --corpus /mnt/nvme2n1/erikg/pf-10gb.txt \
      --out "$d/out.sa" --lcp-out "$d/out.lcp" --scratch "$d/scratch" \
      --threads 24 --budget-bytes 48000000000 --scratch-budget-bytes 60000000000 \
      --memory-gb 48 --scratch-cap-gb 60 ; } > "$d/run.log" 2>&1
  echo "DONE tag=$tag rc=$? sa=$(sha256sum "$d/out.sa" 2>/dev/null | cut -d' ' -f1) lcp=$(sha256sum "$d/out.lcp" 2>/dev/null | cut -d' ' -f1)" >> $PWD/glogs/k5_10g.progress
}
run_one new  $PWD/stage/scatter_sort
run_one base /tmp/pre-keyradix/scatter_sort
echo ALLDONE >> $PWD/glogs/k5_10g.progress
