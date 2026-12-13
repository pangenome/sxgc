#!/bin/bash
set -e
cd /home/erikg/worktrees/sxgc/pi-worktree-7fc20f6d-b689-45ac-98bc-d75914979b3c-s0-0
for MODE in plain rs; do
  ROOT=/tmp/final-product-$MODE
  rm -rf "$ROOT"; mkdir -p "$ROOT"
  EXTRA=()
  if [ "$MODE" = rs ]; then EXTRA=(--range-summaries); fi
  echo "=== $MODE $(date -u +%FT%TZ) load=$(cat /proc/loadavg)"
  /usr/bin/time -v env XSA_PFP_ROW_FUNNEL=direct XSA_IDENTITY=final-direct-$MODE \
    xsa/target/release/xsa build --pfp /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
    --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map \
    -T "$ROOT/scratch" -o "$ROOT/index" -j 64 -m 4G --shards 64 "${EXTRA[@]}" \
    > "$ROOT/build.stdout" 2> "$ROOT/build.stderr"
  sha256sum "$ROOT/index" | tee "$ROOT/sha.txt"
  stat -c '%s' "$ROOT/index" | tee "$ROOT/size.txt"
  grep -E "Elapsed|User time|System time|Maximum resident" "$ROOT/build.stderr"
done
