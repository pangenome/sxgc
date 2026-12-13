# 1 GB exact sideband integration checkpoint

Command (opt-in only, concurrent carry schedule):
```
XSA_M20_LOOKUPS=sideband xsa build --pfp /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map \
  -T <scratch> -o <index> -j 4 -m 48G --shards 4 --range-summaries -v
```
Result: canonical container `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`, 846,903,896 bytes.
Wall 14:02.35, parent max RSS 46,174,520 KiB. Context times 31.466344/52.853778/53.689721/83.535552 s; shard peak sum 5,845,152 KiB. Sideband: payload 446,120,370 B + 128 B headers (this corpus is more repetitive than the 100 MB pin, so it is not the census projection); rows=1,000,000,666; all four shard files were checked.

Independent all-row direct checker (XSBAND01 + XSEP decoder, no product code):
```
SIDEBAND_DIRECT_OK shards=4 rows=1000000666 payload_bytes=446120370 end_rows=1 shard_first=4 doc_boundary=1324874 doc_start=165626 feed_a=3f66a0baa2462fcd feed_b=ab940200f3d326de
```
Checker wall 833.98 s, max RSS 5,519,412 KiB. Every shard-first, END and document-boundary row matches the direct raw context feed.

This run used the integrated forward-path sideband binary before the final conditional-receipt/transport-log/pointer-safety edits. The exact container and sideband bytes are unaffected; a final tree rebuild + 100 MB gate is the remaining verification.
