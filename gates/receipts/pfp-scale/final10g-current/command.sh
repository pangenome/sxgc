D=/mnt/nvme2n1/erikg/ladder/final10g-final
rm -rf "$D"; mkdir -p "$D"
A=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/packed-10g-l2-b1-t4-r1-GWrxev/in/corpus
M=/mnt/nvme2n1/erikg/pilemap100
/usr/bin/time -f 'WALL %e s MAXRSS %M KiB' timeout 14400 \
  /home/erikg/sxgc/xsa/target/release/xsa build --pfp "$A" \
  --docs-map "$M" -o "$D/index" -T "$D/scratch" \
  -j 64 -m 40G --shards 64 --range-summaries -v \
  > "$D/run.log" 2>&1
echo TENG_FINAL_RC=$?
sha256sum "$D/index"
