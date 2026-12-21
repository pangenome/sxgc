#!/bin/bash
set -uo pipefail
RAW=/mnt/nvme2n1/erikg/pf-10gb.txt
MAP=/mnt/nvme2n1/erikg/pilemap100
REF=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/onemode-gates-131037/g10/i.sxi2
CWD_CAND=/home/erikg/worktrees/sxgc/pi-worktree-a134f3cd-c72c-44f5-b456-6a9ae0e01eb4-s0-0
CWD_BASE=/tmp/w105/clean-base
run_one() {
  local CWD=$1 X=$2 W=$3
  rm -rf "$W"; mkdir -p "$W/out"
  uptime > "$W/load-before.txt"; free -m > "$W/free-before.txt"; df -B1 /mnt/nvme1n1 /mnt/nvme2n1 > "$W/df-before.txt"
  ( cd "$CWD" && env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 nice -n 10 \
      /usr/bin/time -v -o "$W/time.txt" \
      "$X" build "$RAW" --docs-map "$MAP" -T "$W/scratch" -o "$W/out/index" \
      > "$W/out.log" 2> "$W/stderr.log" )
  echo RC=$? > "$W/rc.txt"
  uptime > "$W/load-after.txt"; free -m > "$W/free-after.txt"; df -B1 /mnt/nvme1n1 /mnt/nvme2n1 > "$W/df-after.txt"
  if [ -f "$W/out/index" ]; then
    sha256sum "$W/out/index" > "$W/index.sha256"
    cmp "$W/out/index" "$REF" > "$W/cmp.txt" 2>&1; echo $? > "$W/cmp-rc.txt"
    stat -c %s "$W/out/index" > "$W/index-size.txt"
  fi
  du -sb "$W/scratch" > "$W/scratch-bytes.txt" 2>/dev/null || true
}
run_one "$CWD_BASE" /tmp/w105/base-bin/xsa /mnt/nvme1n1/erikg/w105/base-default-10g
run_one "$CWD_CAND" /tmp/w105-target-cand/release/xsa /mnt/nvme1n1/erikg/w105/cand-default-10g
echo ALLDONE > /tmp/w105/10g-pair.done
