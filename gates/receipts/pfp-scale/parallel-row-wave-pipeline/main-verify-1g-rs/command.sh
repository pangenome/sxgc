cd /home/erikg/sxgc
ROOT=/tmp/main-direct-rs-1g.BUJ3sK   # fresh directory used for this receipt
rm -rf "$ROOT"; mkdir -p "$ROOT"
/usr/bin/time -v env XSA_PFP_ROW_FUNNEL=direct \
  ./xsa/target/release/xsa build --pfp \
  /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map \
  -T "$ROOT/scratch" -o "$ROOT/index" \
  -j 64 -m 4G --shards 64 --range-summaries \
  > "$ROOT/build.log" 2>&1
sha256sum "$ROOT/index"
stat -c '%s bytes' "$ROOT/index"
