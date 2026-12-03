# Multiword finite radix — routing and byte-identity qualification

**Boundary:** only the byte-level range census/distribution in `pfp_rows` (and its standalone verifier). Input: dictionary-head owned offsets and frequencies from the aligned parse-rank view. Output: ordered ranges of compressed monotone offset postings. The root still counts two symbols. Refine by decoding **only** the over-target parent; a unary continuation reuses its postings. No new raw scan, sort, rank, suffix-row tape, seam rule, public option or writer. `Emit::sort_slots` still orders dictionary representatives **within** a range; equal complete representatives still use next-parse ranks. This receipt does not qualify allocation/RSS of the whole builder or promote performance.

## Representation and limit

`Route::refine` opens the next `u64` on the transition 7→8, 14→15, etc. Each word has seven MSB-first 9-bit digits (END=0, byte `b`=1+`b`), left aligned in the original 63-bit field. One immutable position represents the **identical complete high words**; the active word has explicit bounds `[lo,hi)`. There is no per-descriptor stored extension even on crossing word 30. `Route::contains` checks the full tuple in the verifier. The hot comparison is factored: visit high prefixes in order, then increasing digits of the next word, packing adjacent occupied children by exact count. A first differing digit is the first differing word's most significant differing field, so the tuple order agrees with finite digit order. The DFS concatenates contiguous ranges in that order. “Equal-count” here means count-sized (not equal-width): uncut prefix groups and the end of each parent can leave a partial range. A range never owes a cut *inside* an equal class.

A split gives strictly smaller heavy children. Between splits a unary non-END digit consumes one byte of a finite representative, without growing the stack or redistributing. An over-target END child consists of identical complete keys: padding it with zeros cannot distinguish members. Stop without another probe; the NOTE names the mass, word and successor-rank resolution. This differs from reaching the unsigned journal limit (`UINT_MAX`) with known unexamined digits; that NOTE says `reason=representation_limit`. No word-count cap was substituted. `w`/`max_depth_used` are measured depth, not a directive; `multiword_buckets` counts depth-seven parents opened into word two once each.

## Worst-case cost of *extending* the reported 1,124,220,407-mass bucket

The PFP disjoint target buys descriptor slots (`load.d`); in the separate occurrence-weighted verifier descriptor count is at most row mass. Let `M=1,124,220,407`, `T=80,789,656`. These are bounds, **not** timings or IO measured at 100 GB.

* Word two: **≤7 count + ≤7 redistribution passes per surviving posting**, across disjoint heavy descendants only. At most `7M=7,869,542,849` count visits, and that many more in the all-splitting upper bound (`14M=15,739,085,698` total). The count journal measures only the census side. One descriptor can drop out at digit 8; a unary digit does not redistribute. In terms of individual parent scan calls, only the initial parent at digit 8 and ≤13 heavy parents per later digit can participate: ≤79 count calls plus ≤79 distributions, *not* 158 full-mass sweeps. Every later word has the same bound on its remaining heavy mass. For longest finite representative `L`, at most `2·(min(L+1,UINT_MAX)−7)` extra traversals per still-heavy posting, plus at most one length check if the journal saturates; there is no promise that 14 digits solve arbitrary data.
* **Zero extension bytes per posting**, not `8M=8,993,763,256` bytes of new key RAM. Each range has one 48-byte `Band` (8 bytes more than before) and one 80-byte `Layout` per stripe, independent of key depth. The histogram is `257×16=4,112` bytes per stripe; one shared 257-entry child map. Adjacent greedily packed child ranges sum to >T, so a parent produces at most `2 floor(M/(T+1))+1 = 27` ranges here. Buffered encoding/decoding plus histogram therefore costs at most `27×8,272 + 2×4,160 + 4,112 = 235,776` bytes per lane (7,544,832 bytes for 32). The grant may select fewer/smaller encoders or put cursors on disk. These are **router buffers**, not whole-process RSS.
* Range metadata is additional. At a single depth the heavy parents are disjoint; their splits add ≤`2 floor(M/(T+1))=26` net ranges. Through word two this parent thus yields ≤183 ranges (`183×(48+80×32)=477,264` bytes of leaf/stripe records at 32 stripes). Root, output, pending and current-child vectors can coexist; the fixed encoder charge uses their capacities and the free-extent map. There is no per-row key array in these tables. Deeper real splits can increase the range count; a unary word alone does not.
* **Posting backing is not key RAM.** During a split the old EF stream remains readable until its children close. As a deliberately loose ceiling, choosing `l=63` in `shape` costs at most `8×count+16` bytes per nonempty stripe slice, so a single child generation of one split needs ≤`8M+16×27×stripes` new EF bytes (≤8,993,777,080 bytes at 32). The actual EF shape minimizes bits and depends on stripe universes and counts. Retired extents are reused; fragmentation/high-water is distinct from live payload. Resident postings are charged to the grant and spilled to scratch; the journal reports extent and peak. No physical-IO saving is inferred from logical count visits.

## Reproduction

Production source `bff0f530` on `radix2-wip` (`xsa` SHA-256 `d487a3238fbf105efc1dc82b7257fb6f6f835eeb4f52351c8ce819db3ee71a8b`). The old synthetic comparator was a private copy of `xsa 0.1.0 (784c9f9140ea)`, SHA-256 `9f373ab44e3a566659f74f4316fe7ccbfb338f009e3e9291e47182b60c63e0b7`; only README commits separate that source from the branch point. Work and fresh per-arm scratch: `~/worktrees/sxgc-radix2/xsa/target/radix2`. No adopted columns. All builds under timeouts; real gates `-j 8`, each pinned to eight CPUs in 44–59, tool/tests within 44–63. No systemd scope, swap/RSS cap experiment, or run from the production scratch. Some independent arms overlapped; wall includes published product, not subsequent independent checksum/`cmp`.

```
timeout 420s taskset -c 44-51 cargo build --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml
timeout 1000s taskset -c "$CPUS" xsa/target/release/xsa build --pfp "$IN/raw" --docs-map "$IN/map" -m "$GRANT" -j 8 --shards 1 --consumers "$C" -T "$FRESH/scratch" -o "$FRESH/index" -v
```

Inputs under `/mnt/nvme2n1/erikg/TAPEREADER/sandbox`: `real-v10-map100-S4bZm0/inputs` (100,000,503 B) and `rolling-build-1g-U4MRhu/in` (1,000,000,665 B). Pins read from `BUILD_DONE` in `gates/receipts/pfp-scale/io-amp-{100m-j8-m1G,1g-j8-m48G}/build.log`. Each gate checked `sha256sum` **and** byte-compared to the existing passing `index.sxi2`.

| bytes / dial / C | pin | w | multiword | buckets | ranges | max_bucket / target | raw→prepared s | emit s | wall s | max RSS KiB¹ |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|
| 100 MB / 256M / 1 | `ee8d83b1d41a9cca…` | 207 | 2 | 55147 | 1549 | 130026 / 130217 | 3.776 | 64.983 | 69.32 | 393780 |
| 100 MB / 1G / 1 | `ee8d83b1d41a9cca…` | 11 | 1 | 20626 | 116 | 1154509 / 1177997 | 3.385 | 57.881 | 61.76 | 894928 |
| 100 MB / 2G / 1 | `ee8d83b1d41a9cca…` | 2 | 0 | 18889 | 42 | 2282770 / 2575036 | 3.792 | 56.276 | 60.52 | 1956248 |
| 1 GB / 48G / 1 | `5aa10baceb00b657…` | 2 | 0 | 25871 | 17 | 21884117 / 58636206 | 34.247 | 656.693 | 694.36 | 45388216 |
| 1 GB / 48G / 4 | `5aa10baceb00b657…` | 2 | 0 | 25871 | 17 | 21884117 / 58636206 | 33.606 | 364.935 | 401.73 | 45396024 |

¹ GNU time max RSS, not summed pipeline RSS or sort-array occupancy. In particular the 256M process reading the mapped corpus exceeds 256 MiB RSS; this is a grant-adaptation/product gate, not a whole-process memory-fit receipt. Logical posting extent/peak are in the lines below, not physical traffic or an isolated speed comparison.

* 100 MB SHA-256: `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`.
* 1 GB SHA-256: `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`.

100 MB at 1G split the previously whole seven-space prefix (1,474,417). At 256M descendants of the seven-space prefix reached word 30; the seven-hyphen prefix (281,047) also needed extension, through word 6. These first-word keys decode from the corresponding prior one-word `lo` fields (`595638507272421921`, `830283979834285102`). At 2G no prefix needed even a third digit. All three new journals have `max_bucket <= target` and no keep-whole note. At **1 GB neither consumer arm has any multiword buckets**: 938,179,281 root offsets, **zero** refined offsets. Consumers change the downstream writer, not the radix comparator.

### 1 GB before and after; 100 MB after (verbatim producer records)

Before: passing `fused1g` / `par4g1` logs from `~/worktrees/sxgc-bfull/target/bfull` (the invocations and pins are in `xsa/tests/receipts/run_encoders.json`). These are archived observations, not new baseline builds. Root census counts also agree with the checked-in 1 GB io-amp log.

```
build --pfp: stream-finish consumers=1 sa_stride=6
PFP_RADIX w=2 buckets=25871 ranges=17 max_bucket=21884117 depth_passes=1 grant=51539607552 dictionary=25336659 census_bytes=1876358561 census_s=1.930205 refined_offsets=0 census_posting_bytes=0 posting_extent=790797120 posting_peak=790797120 source=rank_view_heads root_offsets=938179281 root_census_s=1.930205 census_unit=logical_key_bytes
build --pfp: stream-finish consumers=4 sa_stride=6
PFP_RADIX w=2 buckets=25871 ranges=17 max_bucket=21884117 depth_passes=1 grant=51539607552 dictionary=25336659 census_bytes=1876358561 census_s=1.692017 refined_offsets=0 census_posting_bytes=0 posting_extent=790797120 posting_peak=790797120 source=rank_view_heads root_offsets=938179281 root_census_s=1.692017 census_unit=logical_key_bytes
```

After:

```
b1
PFP_RADIX w=2 buckets=25871 ranges=17 max_bucket=21884117 depth_passes=1 grant=51539607552 dictionary=25336659 census_bytes=1876358561 census_s=2.326619 refined_offsets=0 census_posting_bytes=0 posting_extent=790797120 posting_peak=790797120 source=rank_view_heads root_offsets=938179281 root_census_s=2.326619 census_unit=logical_key_bytes max_depth_used=2 multiword_buckets=0 target=58636206
b4
PFP_RADIX w=2 buckets=25871 ranges=17 max_bucket=21884117 depth_passes=1 grant=51539607552 dictionary=25336659 census_bytes=1876358561 census_s=3.051806 refined_offsets=0 census_posting_bytes=0 posting_extent=790797120 posting_peak=790797120 source=rank_view_heads root_offsets=938179281 root_census_s=3.051806 census_unit=logical_key_bytes max_depth_used=2 multiword_buckets=0 target=58636206
a256M
PFP_RADIX w=207 buckets=55147 ranges=1549 max_bucket=130026 depth_passes=206 grant=268435456 dictionary=2689467 census_bytes=359291813 census_s=4.404434 refined_offsets=168422782 census_posting_bytes=215968136 posting_extent=150503048 posting_peak=150503048 source=rank_view_heads root_offsets=95434516 root_census_s=0.282879 census_unit=logical_key_bytes max_depth_used=207 multiword_buckets=2 target=130217
a1G
PFP_RADIX w=11 buckets=20626 ranges=116 max_bucket=1154509 depth_passes=10 grant=1073741824 dictionary=2689467 census_bytes=216141698 census_s=0.924996 refined_offsets=25272667 census_posting_bytes=26578216 posting_extent=112161096 posting_peak=112161096 source=rank_view_heads root_offsets=95434516 root_census_s=0.244839 census_unit=logical_key_bytes max_depth_used=11 multiword_buckets=1 target=1177997
a2G
PFP_RADIX w=2 buckets=18889 ranges=42 max_bucket=2282770 depth_passes=1 grant=2147483648 dictionary=2689467 census_bytes=190869031 census_s=0.233220 refined_offsets=0 census_posting_bytes=0 posting_extent=95426712 posting_peak=95426712 source=rank_view_heads root_offsets=95434516 root_census_s=0.233220 census_unit=logical_key_bytes max_depth_used=2 multiword_buckets=0 target=2575036
```

### Synthetic and regression gates

`timeout 90s taskset -c 56-63 python3 xsa/tests/finite_route64_multiword.py xsa/target/release/xsa xsa/target/radix2/old-xsa` passed. The 1,679-byte five-symbol family has 23-byte A runs between tags, including real NUL/0xff, with a short terminal run. Old: `w=7 buckets=51 ranges=14 max_bucket=1097`, `target=105 action=keep_whole`. New journal:

```
PFP_RADIX_EXTEND w=7 word=1 next_word=2 bucket=1097 target=105 max_child=1032 child_ranges=3
PFP_RADIX_EXTEND w=14 word=2 next_word=3 bucket=642 target=105 max_child=577 child_ranges=3
PFP_RADIX_EXTEND w=21 word=3 next_word=4 bucket=192 target=105 max_child=128 child_ranges=3
PFP_RADIX w=23 buckets=124 ranges=45 max_bucket=64 depth_passes=22 grant=1073741824 dictionary=39 census_bytes=19576 census_s=0.131909 refined_offsets=16233 census_posting_bytes=7208 posting_extent=4456 posting_peak=4456 source=rank_view_heads root_offsets=1679 root_census_s=0.005978 census_unit=logical_key_bytes max_depth_used=23 multiword_buckets=1 target=105
```

`FINITE_ROUTE n=1679 m=39 team=1 k=39 descriptors=1679 bands=45 oversize_buckets=0 max_band_descriptors=104 pages=64 directory=24 arrays=7388916 wire=1976 populated=1792 bound_files=2288 root=91979c3d16871e5b59eb6c48d256d167c9c77dd4618ab4537c5a59863da32a11`

All 1,679 decoded offsets were within their full tuple bounds; maximum packed range **104/105**. An independent finite-byte-string grouping checks counts, depth, visits (16,233), range count and largest bucket. Product SHA-256 `f421e0c38b0e296936cd96590d80ddd7af7c4e70e9e497defa0548a98849dd27`, also byte-compared to old.

Separate 298-byte overlapping-trigger fixture: all 29 complete representatives in the remaining heavy class are equal, **not** an insufficient key width. Old `w=7` kept three prefixes whole; new `w=10` has exactly one `PFP_RADIX_NOTE w=10 word=2 … bucket=29 target=19 action=keep_whole reason=identical_complete_finite_keys resolution=successor_rank`. No scan after this END. Product SHA-256 `166c1583b54e93e6138c3c8cc5e2cb35a3603e387c2776c356c7e0e28f0ddc36`, byte-identical to old. The public router and byte-string oracle cover this fixture; the standalone verifier's separate hard `inverse + postings <= 2N` scratch rule does not fit it and was not weakened. An initial all-256-symbol synthetic candidate hit v10's absent-END-code input refusal; it was not a product mismatch.

`python3 xsa/tests/build_pfp.py xsa/target/release/xsa`, `python3 xsa/tests/test_durable_piece.py` (5 tests), `python3 xsa/tests/build_agc.py xsa/target/release/xsa` all passed on the new release (AGC `db1275738f3fbd7124ec0780f94e99609350f85b9eb11faeddd136f7b2118de7`).

**Not run:** 10 GB (outside 28-minute wall), 100 GB (not authorized), or a multi-gigabyte finite window reaching `UINT_MAX`. The next authorized 100 GB journal must show the supplied 1,124,220,407 parent extending beyond digit seven and the final `max_bucket <= target`, no `keep_whole` note. If it instead reports proven complete equality, that is a different data finding for the successor-rank route, not success of the predicted cut. No extrapolated performance or physical-IO claim.
