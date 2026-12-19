# W52: 1 GB full lexical-superband exact pin + compact metadata prototype

Base: main `0158eb7a` (W56 promotes the W47/W48/W49 fast stack as the
unconditional, only default `xsa build` path). Isolated worktree only; no
push/merge; no Emender/Tier-2/Architecture-B edits.

**Policy framing.** The lexical-superband prototype is not a selectable builder
and adds no product flag, private gate or alternate default. It remains an
existing private compile/runtime-gated prototype
(`PFP_LEXICAL_SUPERBAND`, `PFP_SHAPE_RADIX_DIRECTORY`,
`PFP_LEXICAL_SUPERBAND_FULL`, `PFP_RANK_METADATA_CACHE`) exercised as a
disk/local-scale improvement to the one promoted default path. The W52 metadata
reduction is folded **inside** the existing `PFP_RANK_METADATA_CACHE` path for
dense full-partition union caches: no new flag, env gate or build mode. Sparse
or partial caches (W35 prefix/pair caches) keep the existing streaming
`rankcache::Reader` path unchanged, and the default `xsa build` path, product
pins, journal v4, chi-only writer and tail-v2 contract are unchanged.

## 1. Exactness

### Full 1 GB canonical container pin

`lexical_superband_full_gate.py --profile 1g --compact-selection
--shared-rank-cache` (fresh scratch, taskset `128-191`, 64 workers, grant
8 GiB) passed with 23 ordered superbands and the canonical 1 GB pin:

* **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**
  **846,903,896 bytes** (`pin_exact=true`);
* rows `1,000,000,666` (= n+1), runs `368,036,627`, row stream SHA-256
  `bd2205b38b0149a4d882befe53c390e79c2a361c52562c52072661b2d06ae902`,
  every local band row stream equal to its global oracle slice
  (`band_row_hashes_equal=true`); 22 fresh + 1 terminal boundary, 22 partial
  m1 boundary blocks;
* all seven stitched members equal the single-group oracle and the final
  container (N-way stitch regrouped 368,036,627 runs; 3,640 cross-group m13
  repairs applied, 0 oracle fixes): m1 `343,149,688` / 368,036,627 /
  `19c44976…`, m4 `12` / 0 / `0da64314…`, m7 `256` / 256 / `0f39e409…`,
  m10 `0` / 368,036,627 / `e3b0c442…`, m11 `46,004,600` / 5,750,573 /
  `a52cebc4…`, m12 `2,920,280` / 359,411 / `ebf17c45…`, m13 `268,197,544` /
  11,160,101 / `d2142138…`;
* final container members: m5 `133,324,298` / 283,296,927 /
  `e19d4514…`, m15 `371,440` / 165,626 / `145e85d0…`, m20 `52,935,304` /
  1,000,000,665 / `5bdbfc6f…`;
* chi raw union 283,296,927 entries / 2,266,375,416 B, order and multiset
  equal, SHA-256 `27906382…`; compressed chunks 133,358,793 B,
  SHA-256 `38df1115…`, equal to oracle and per-band production chi-only
  chunks equal canonical conversion;
* tail-v2 fold: 23 partials 100,971,368 B → folded 53,306,768 B,
  SHA-256 `20b8b5ec3feb3e75a7db2fd4851debde39a9bffced02715f7d2b6119f95daee6`
  (equals the W45 canonical 1 GB trailer), equal to the oracle single partial;
* 25 named refusals, `forbidden_spools=[]`; W30 dispatch prefix parity
  (9/9 checks), W30 selector parity on bands 0/14/22, equal-key closure probe
  (`09090909097d0a0909`, partition descriptors/rows exact, `equal_split=false`)
  and the continued-boundary probe (`0920`/`0940`, open carry, forced-fresh
  refused twice).
* Directory `203,776,000` B SHA-256 `f9294e5f…`; 23-band plan target 50 M rows;
  shared cache 1,449,984,000 B, 31,784,026 records / 25,336,659 groups /
  68,289,896 RMQ values, 93,759 record + 83,237 group pages, 4-byte fields,
  index stride 64, digest `15238473416912294135` (verify pass 353,992 page
  loads).

**Gate assertion fix.** The 1 GB full-corpus gate was previously unrun and a
first old-path attempt stopped at band 13 on a gate-only string assert: state
files store full key hex (`size_t(-1)`), while manifest boundary hex caps at
128 bytes, and 1 GB keys exceed 128 B (band 12's last key is 213 B). The gate
now compares state full hex length + manifest capped hex prefix
(`key_hex_matches`); no product/plan/container change was involved. That first
old-path partial run supplied the legacy 1 GB baseline measurements for bands
0–12; bands 14–22 old-path measurements come from re-running the pre-W52
private manifest lab (`0158eb7a` source) on the same selections/state/carry,
and all 23 old-path manifests/states equal the compacted-run manifests/states
byte-for-byte (scratch fields excluded).

### 100 MB and 1 GB band exactness of the compacted path

* Full 100 MB 12-band gate with compact XSBANDS2 + shared cache + compacted
  metadata: **pin `ee8d83b1…` / 91,598,584 B exact**, rows `100,000,504`, runs
  `38,647,521`, row SHA `a22b816a…`, 25 refusals, no spools; all 12 row hashes
  and all 12 manifest JSONs equal the W39 receipt.
* All 23 1 GB manifests/states and the full 1 GB row stream/stitch/chi/tail/pin
  above are produced by the compacted path. Closure counts are identical to
  the W39 cache path: 100 MB shared probe hits `25,862,317`, records_cached
  `35,813,591`, groups_cached `23,735,396`; 1 GB probe hits `397,411,099`,
  records_cached `646,875,577`, groups_cached `359,980,181`, misses `0`.
* W33 default (no cache, classic `build_rank_maps`) gate re-run: pin
  `ee8d83b1…` exact, same row hash, `selection_compact=false`, metadata sum
  `5,826,766,336` B unchanged. W39 gate re-run: pass (including W35 100 MB
  sparse/partial cache regression: 20 refusals, pair partial 4,485 pages,
  pair full 4,637 pages, prefix rows `fe8f55f1…`).

## 2. Metadata compaction prototype

Implementation (`occurrence_rank_cache.hpp`, `lexical_superband.hpp`,
private lab printers only; no new gate/flag):

* `rankcache::SharedStore` decodes the existing `XSRKMC01` cache once per
  process through the open `Reader`, validating page checksums, dense record
  order (`records == m`, ranks 1..m), record field extents and all group RMQ
  trees; stores records/group metadata/RMQ trees at the cache's field width
  (4 B at 100 MB/1 GB) in compact arrays.
* Dense-cache selection views (`SuperbandView` selection-stream constructor)
  consume `XSBANDS2` delta-varint type records without materialising a
  per-band `TypeSel` vector; they retain only 32-bit `head_ranks` /
  `head_end` arrays (12 B/type, requires `m < 2^32`) plus a per-band closure
  membership bitset (`m` bits, 3.97 MB at 1 GB). No per-band `RankRec` (88 B),
  no per-band `group_rmq_data` copy, no per-band `TypeSel` (56 B).
* Rank lookup is O(1) dense (`rank-1` record), per-group RMQ is served by
  exact `(head, freq)` from the shared store, and per-group/type cached
  closure membership is preserved exactly (closure counts match W39).
* Sparse/partial caches (W35) refuse the dense fast path condition
  (`records == m`) and keep the original streaming path unchanged. Named
  bounds: dense full-partition cache required; `m < 0xffffffff` for 32-bit
  head/end arrays.

### Results (measured)

| quantity | 100 MB old W39 path | 100 MB compacted | 1 GB old path (observed) | 1 GB compacted |
|---|---:|---:|---:|---:|
| local metadata sum | 5,826,767,296 B | **194,709,760 B (29.9× less)** | 97,137,477,096 B | **2,971,356,240 B (32.7× less)** |
| + shared store once | — | 351,239,012 B (16.6× less) | — | 4,514,065,628 B (21.5× less) |
| metadata / global View scratch | 100.0× | **3.34×** | — | **4.59×** |
| rank_map_s sum | 29.606 s | 1.867 s | 686.736 s (23-band manifest) | 21.207 s |
| view_s sum | 32.019 s | 13.014 s | 731.653 s | 161.696 s |
| max emit RSS | 1,507,944 KiB | 895,112 KiB | 13,254,692 KiB | **6,711,356 KiB** |
| emit wall sum | 278.4 s | 450.3 s* | 2,823.7 s (bands 0–12) | 2,610.9 s (all 23) |
| working disk before final | 1,366,016,709 B | — | — | 13,809,336,590 B |
| final container | 91,598,584 B `ee8d83b1…` | same | — | 846,903,896 B `5aa10bac…` |

\* timings are host-directional: the 100 MB runs were taken under heavy
sibling load (W57 full 100 GB gate etc., loadavg ~260); exactness, metadata,
disk and pins are unaffected.

The 1 GB compacted run metadata sum `2,971,356,240 B` is 32.69× below the
23-band old path `97,137,477,096 B` and 21.52× even counting the one-time
1,542,709,388 B shared store. In-process shared probe over all 23 bands
(one `SharedStore`, one full cache decode: 176,996 page loads / 1,449,951,232 B
once) sums the same 2,971,366,176 B retained metadata (9,936 B = 432 B/band
`sizeof` compile-unit padding difference) and 65.6 s rank_s + 69.4 s view_s.
The 100 MB shared probe loads all 17,901 cache pages once for both 8-page and
20,000-page reader windows (W39's 314,470 load figure came from repeated
per-band page loads before the in-process compact store).

### Working disk and resources (1 GB compacted, fresh scratch)

* selection files `2,220,450,086 B` (compact XSBANDS2, 359,980,181 type
  records; scan 68.2 s / finalize 19.7 s); local groups `660,272,728 B`; carry
  `3,836,896 B`; chi raw fragments `2,266,375,416 B`; chi chunks
  `133,358,793 B`; tail partials `100,971,368 B`; oracle group
  `660,272,728 B`; oracle chi `2,266,375,416 B`; final container
  `846,903,896 B`; total work before final `13,809,336,590 B`.
* monitor (1 s samples, 5,533 samples over 6,709 s): peak tree RSS
  `16,447,296 KiB`, peak tree PSS `16,436,767 KiB`; task pool 5 processes
  (gate Python holds band rows). Phase peaks: `select-all` 3.3 GB, `cache-build`
  9.53 GB, `emit-local` 6.75 GB, `emit-global` 2.50 GB, `stitch` 2.00 GB,
  `chi-convert` 8.88 GB, `range-fold` 1.28 GB, `assemble` 2.34 GB.
  Occupancy is low because the local emit/oracle expand loop is mostly
  single-job per band (avg ~0.85 cores emit-local, ~1.3 cores emit-global in
  1 s sampling including idle gaps; task pool `--workers 64` does not
  parallelise the sequential band/job expand loop).
* host contention: `loadavg_start [12.06, 57.63, 89.74]`,
  `loadavg_end [262.58, 262.0, 233.96]`; sibling W48 10 GB plans and the W57
  fresh full 100 GB default gate ran concurrently during the run. Timings are
  contended/directional; all exact hashes, pins, metadata/disk ledgers and
  refusals are deterministic. Inputs were read-only and verified unchanged.

### Per-band measurements (1 GB compacted; old-path comparison from legacy)

| band | rows | types | ranks | sel MB | cache pages/hits | retained MB | old-path MB | x | rank_map s | view s | emit s | emit RSS MB | emit PSS MB |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 49,234,119 | 9,848,615 | 10,725,807 | 62.3 | 176996/10725807 | 82.8 | 3019 | 36.5× | 0.606 | 6.578 | 158.2 | 6290 | 6325 |
| 1 | 48,324,911 | 17,852,380 | 19,748,524 | 109.3 | 176996/19748524 | 146.8 | 4629 | 31.5× | 1.030 | 7.378 | 132.6 | 6530 | 6565 |
| 2 | 45,337,074 | 16,776,841 | 18,441,404 | 103.0 | 176996/18441404 | 138.2 | 4283 | 31.0× | 0.997 | 7.295 | 140.7 | 6292 | 6332 |
| 3 | 48,293,586 | 17,318,996 | 19,113,280 | 106.3 | 176996/19113280 | 142.5 | 4565 | 32.0× | 1.041 | 7.176 | 142.2 | 6420 | 6458 |
| 4 | 48,466,858 | 14,024,208 | 15,223,721 | 87.3 | 176996/15223721 | 116.2 | 3930 | 33.8× | 0.812 | 6.857 | 129.8 | 6442 | 6483 |
| 5 | 49,776,462 | 13,473,143 | 14,777,109 | 83.9 | 176996/14777109 | 111.8 | 3777 | 33.8× | 0.822 | 6.879 | 109.9 | 6452 | 6493 |
| 6 | 44,853,186 | 16,541,284 | 18,322,003 | 101.8 | 176996/18322003 | 136.3 | 4351 | 31.9× | 1.018 | 7.153 | 108.8 | 6324 | 6362 |
| 7 | 32,398,188 | 14,772,802 | 16,223,501 | 91.5 | 176996/16223501 | 122.2 | 4065 | 33.3× | 0.850 | 6.840 | 82.7 | 5780 | 5821 |
| 8 | 49,546,937 | 17,432,651 | 19,413,186 | 106.9 | 176996/19413186 | 143.4 | 4603 | 32.1× | 0.986 | 7.122 | 126.2 | 6510 | 6546 |
| 9 | 49,973,150 | 17,612,647 | 19,577,592 | 107.9 | 176996/19577592 | 144.9 | 4610 | 31.8× | 1.019 | 7.061 | 127.5 | 6552 | 6596 |
| 10 | 49,789,980 | 17,399,147 | 19,310,326 | 106.7 | 176996/19310326 | 143.2 | 4597 | 32.1× | 1.005 | 7.001 | 127.4 | 6528 | 6561 |
| 11 | 46,406,758 | 16,998,081 | 18,801,725 | 104.4 | 176996/18801725 | 140.0 | 4516 | 32.3× | 0.994 | 7.117 | 119.6 | 6380 | 6421 |
| 12 | 49,268,677 | 17,558,991 | 19,551,657 | 107.6 | 176996/19551657 | 144.5 | 4613 | 31.9× | 1.006 | 7.056 | 128.1 | 6554 | 6587 |
| 13 | 33,920,134 | 14,537,387 | 15,932,498 | 90.1 | 176996/15932498 | 120.3 | 4030 | 33.5× | 0.861 | 6.873 | 84.0 | 5746 | 5785 |
| 14 | 17,689,732 | 10,295,654 | 11,196,760 | 65.2 | 176996/11196760 | 86.3 | 3249 | 37.6× | 0.648 | 6.731 | 47.1 | 4996 | 5035 |
| 15 | 49,105,433 | 17,785,975 | 19,760,743 | 109.0 | 176996/19760743 | 146.3 | 4636 | 31.7× | 1.074 | 7.313 | 125.3 | 6524 | 6562 |
| 16 | 48,920,992 | 17,480,070 | 19,461,122 | 107.2 | 176996/19461122 | 143.8 | 4588 | 31.9× | 1.030 | 7.165 | 119.6 | 6542 | 6576 |
| 17 | 19,152,216 | 10,629,610 | 11,579,295 | 67.3 | 176996/11579295 | 89.0 | 3319 | 37.3× | 0.684 | 6.914 | 52.6 | 5148 | 5184 |
| 18 | 43,647,906 | 16,956,827 | 18,785,218 | 104.1 | 176996/18785218 | 139.6 | 4529 | 32.4× | 0.965 | 6.960 | 106.2 | 6246 | 6283 |
| 19 | 44,312,514 | 16,716,158 | 18,393,045 | 102.7 | 176996/18393045 | 137.7 | 4348 | 31.6× | 0.977 | 7.022 | 116.8 | 6306 | 6339 |
| 20 | 47,586,729 | 17,251,767 | 19,243,126 | 105.9 | 176996/19243126 | 142.0 | 4570 | 32.2× | 0.987 | 6.991 | 125.9 | 6476 | 6507 |
| 21 | 41,616,456 | 16,285,422 | 18,019,611 | 100.3 | 176996/18019611 | 134.3 | 4301 | 32.0× | 0.940 | 7.180 | 102.9 | 6206 | 6239 |
| 22 | 42,378,668 | 14,431,525 | 15,809,846 | 89.6 | 176996/15809846 | 119.4 | 4009 | 33.6× | 0.853 | 7.033 | 96.8 | 6112 | 6178 |

(`cache pages/hits` is per-process shared-store load page loads / per-band
selected-rank hits; each band process loads the 1,449,984,000 B cache once,
176,996 pages. `emit PSS MB` is monitor peak per-band PSS, filtered to per-band
execution phases; per-band table source in `summary.json`.)

### Scaling 100 MB → 1 GB (compacted path, 10× rows)

* rows `9.99996×`; selection bytes `15.31×`; cache file `9.89×`; metadata sum
  `15.26×` (per-Mrow `1.947 MB` → `2.971 MB`, sublinear type sharing);
  rank_map_s `11.36×`; view_s `12.42×` (store load per band); expand_s
  `5.61×`; emit wall `5.80×`; working disk `10.11×`; max emit RSS `7.50×`.
* Old-path observed 100 MB→1 GB: metadata sum `16.67×` (5.83 GB → 97.14 GB),
  rank_map_s `23.2×`, view_s `22.9×`; compacted path reduces metadata to
  `4.59×` global View scratch (647.6 MB) and 32.7× below old path.

## 3. Gates, refusals, limitations, reproduce

Gates re-run: full 1 GB compacted (23 bands), full 100 MB compacted (12 bands),
W39 selection/rank-cache gate (pass; includes W35 100 MB gate), W33 default
100 MB gate (pass, classic no-cache path, metadata unchanged). 25 refusals in
both full gates; 0 forbidden spools; inputs unchanged.

Supporting checks: `shape_radix_directory_gate.py --profile synthetic --compile`
passes (44 checks, `private_header_references=[]`; only the private source-scan
allowlist gained the two new W52 private test scripts). `cargo test --release
--locked` (xsa) is 132 passed / 4 failed / 2 ignored; the four failures are
pre-existing on promoted base `0158eb7a` (`chain` retired-flag tests and one
`qlite::consult_tests` row-bit test; W52 changes no Rust/product source) and
are logged in `supporting/cargo-test.log`.

Limitations / risks:
* Shared-store fast path requires a dense full-partition union cache
  (`records == m`) and `m < 2^32` for 32-bit head/end arrays; sparse/partial
  caches keep the old path (declared refusals if forced).
* Per-band processes in this gate each decode the shared store once; the
  in-process probe shows one decode across all bands (176,996 page loads once).
  A single process at Pile scale would need chunked/streamed store access
  (W53/W54); 100 GB/Pile not attempted here.
* Old-path 1 GB emit timings/RSS were measured only on bands 0–12 (first
  partial run); old-path metadata/rank_map/view were completed for all 23 bands
  via old-source manifest probes. Compacted 1 GB emit is measured all 23 bands.
* Timings were taken under heavy sibling-host load (W48 10 GB plans, W57 full
  100 GB gate), loadavg ~12→262; use only directionally. Exact pins, hashes,
  metadata/disk ledgers and closure counts are deterministic.

Reproduce:
```
# Full 1 GB compacted-path exact gate (fresh scratch):
python3 xsa/tests/lexical_superband_full_gate.py --profile 1g \
  --work /tmp/w52-1g-full2 --evidence /tmp/w52-ev/full-1g2 \
  --compact-selection --shared-rank-cache --workers 64 --grant 8589934592

# W52 wrapper (reuses full run, old-path probes, 100 MB proto, W39/W33 gates):
python3 xsa/tests/lexical_superband_1g_full_w52_gate.py \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/lexical-superband/1g-full-w52 \
  --reuse-full-1g --full-1g-work /tmp/w52-1g-full2 --full-1g-evidence /tmp/w52-ev/full-1g2 \
  --full-1g-monitor /tmp/w52-ev2/monitor-1g.jsonl --full-1g-load-start /tmp/w52-ev2/load-1g2-start.txt \
  --legacy-1g-evidence /tmp/w52-ev/full-1g --legacy-1g-work /tmp/w52-1g-full \
  --oldpath-lab /tmp/w52-old-src/lab_cache_old --proto-100m-work /tmp/w52-100m-full
```
Evidence: `summary.json` (all per-band/aggregate metrics, refusals, PSS/RSS/
occupancy, legacy old-path comparison, probe lines, scaling, regressions),
`commands.txt`, `source.sha256`, `full-1g/`, `legacy-1g-oldpath-manifests/`,
`legacy-1g-oldpath-run1/`, `w39-regression/`, `w33-regression/`, `monitor/`,
`proto-*-probe*.stderr`.
