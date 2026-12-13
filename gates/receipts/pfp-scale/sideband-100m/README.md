# 100 MB exact sideband integration checkpoint

Command (opt-in only):
```
XSA_M20_LOOKUPS=sideband xsa build --pfp <raw> --docs-map <map> -T <scratch> -o <index> -j 4 -m 2G --shards 4 -v
```
Result: canonical container `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`, 91,598,584 bytes.
Sideband: 4 files, payload 80,608,129 B + 128 B headers, emitted in the pfp_rows forward path (`source=forward_stream`); no `split_sideband`/global repack remains.
Direct all-row checker:
```
SIDEBAND_DIRECT_OK shards=4 rows=100000504 payload_bytes=80608129 end_rows=1 shard_first=4 doc_boundary=132437 doc_start=16556 feed_a=92440566ceb92c3e feed_b=faf8c8369aca9b29
```
The direct feed digest is computed independently from raw bytes and the XSEP map; the sideband feed matches it for every row including END, shard-first and document boundaries.

`xsa/tests/build_pfp_sideband.py` (100 MB) passed exact build, direct check, public-link resume, forced band-stage resume (adopts shard-rows and shard.0..3 without re-emitting sidebands), and named refusals:
- corrupt sideband.0: `RESUME_REUSE_REFUSED stage=shard-rows field=output_sha256`
- truncated sideband.1: `RESUME_REUSE_REFUSED stage=shard-rows field=output_size`
- missing sideband.2: `RESUME_REUSE_REFUSED stage=shard-rows field=output_missing`

`python3 xsa/tests/build_pfp_range_summaries.py <binary>` also passed on the same binary: canonical `ee8d...`, 91,598,584 bytes.

Latest checkpoint note: the 100 MB runs above were made before the final conditional-receipt/transport-log/pointer-safety edits. The final tree still needs a rebuild and one rerun of `build_pfp_sideband.py`; no 1 GB rebuild is needed or requested.
