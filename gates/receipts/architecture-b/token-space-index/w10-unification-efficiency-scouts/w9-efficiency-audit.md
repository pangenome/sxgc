# Code Context

## Files Retrieved
1. `/mnt/nvme2n1/erikg/xstk2-100gb-w9-layerflat/logs/build.stderr.log` (lines 1-114) - W9 stage counters (`TOKEN_BUILD_STATS`, `TOKEN_SPACE_EXPANSION_RESIDENT`, `TOKEN_BUILD_BUDGET`, `PFP_LIFT_TIME`).
2. `/mnt/nvme2n1/erikg/xstk2-100gb-w9-layerflat/logs/time_v.txt` (lines 1-30) - W9 user/sys CPU, wall, faults, context switches, IO.
3. `/mnt/nvme2n1/erikg/xstk2-100gb-w9-layerflat/monitor.jsonl` (738 rows, t=61.5..45679.2s) - scratch alloc/logical/files, tree RSS, cgroup, loadavg timeline.
4. `/mnt/nvme2n1/erikg/xstk2-100gb-w9-layerflat/{build_record.json,command.json,postbuild_corrected.json}` - peaks/cgroup/identity and exact -j16 command.
5. `/home/erikg/sxgc/gates/receipts/architecture-b/token-space-index/100gb-build-w131/logs/build/w131_100gb_build.stderr.log` (lines 110-135) - W131 stage counters (`expansion_ms=5233632.71`, `s4_lf_ms=5107618.88`).
6. `/home/erikg/sxgc/gates/receipts/architecture-b/token-space-index/100gb-build-w131/metrics.json` and `build_record.json` - W131 wall/CPU/scratch/RSS.
7. `/home/erikg/sxgc/gates/receipts/pfp-scale/one-day-combined-100g-w118/metrics/metrics.json` (lines near `assembly_profile`, `balanced_fold`, `avg_cores=94.26`) - W118 byte-path wall/cores/lanes.
8. `/home/erikg/sxgc/gates/receipts/architecture-b/token-space-index/1tb-wave5..8-integration/README.md` - LAYERFLAT ladder (100MB 116→68.6→37.8s; 1GB 377.3s; 10GB 3,498.6s; scratch).
9. `/home/erikg/sxgc/gates/receipts/performance/w131-p5-profiler/{README.md,findings.json}` - measured stage attribution, occupancy, rayon pool, S4 single-core baseline, LF walk calibration.
10. `/home/erikg/sxgc/xsa/src/symbol_expansion.rs` (plus ranges cited below) - S3-LAYERFLAT engine, hole-punch, caches, merge.
11. `/home/erikg/sxgc/xsa/src/bounded.rs` (lines 30-113, 315-420) - stage credit/scratch/wall projections.
12. `/home/erikg/sxgc/xsa/src/token_build.rs` (lines 130, 1405, 1600-1604) - `-j` -> workers/S1 lanes.
13. `/home/erikg/sxgc/docs/resource-policy.md` (lines 54-119, 212) - flat-phase projection terms, hole-punching policy, cgroup page-cache caveat.
14. `/home/erikg/sxgc/docs/token-path-perf-plan.md` (lines 1-90) - W118 comparison and convergence plan.
15. `/home/erikg/sxgc/gates/token_space_xstk2_100gb_w9_layerflat.py` (lines 110-135, 236-318) - W9 runner/monitor.
16. `/home/erikg/sxgc/gates/token_path_stage_profiler.py` (lines 1-70, 118-160, 440-540) - reusable occupancy/IO/syscall/scratch profiler.

## Key Code

### W9 measured numbers (exact sources)
`build.stderr.log:114` `TOKEN_BUILD_STATS`:
- `wall_s=45676.412`, `tokenize_ms=3222226.72` (3,222s), `expansion_total_ms=41335448.80` (41,335s), `expansion_ms=39911879.10` (39,912s), `s4_wavelet_ms=402940.71` (403s), `s4_decode_ms=375088.78` (375s), `s4_lf_ms=0.00`, `pack_ms=147800.81` (148s), `index_validation_ms=122278.51` (122s), `peak_rss_kb=71876964`.

`logs/time_v.txt`: user 299,025.11s, sys 139,561.58s (438,587 CPU-s total), CPU 960%, wall 12:41:17, max RSS 130,668,960 kB, major faults 2,009,465, minor faults 4,766,964,881, voluntary ctx switches 229,158,645, file-system inputs 1,389,918,488, outputs 26,728,924,736.

`build_record.json` peaks: `memory.peak=450,293,854,208` B (419.3 GiB), `scratch_allocated_bytes=443,865,329,664`, `scratch_logical_bytes=1,559,613,308,799`, `scratch_files=6096`, `tree_rss_kb=136,076,380`, `xsa_rss_kb=71,489,588`; final cgroup stat `anon=5.22GB`, `file=220.68GB`, `workingset_refault_file=98,241,634`, `pgmajfault=1,566,311`; `memory.events` max/oom/oom_kill all 0; `memory.pressure` total 49.76s.

`build.stderr.log:112` `TOKEN_SPACE_EXPANSION_RESIDENT stage=S3 charge_bytes=33,796,991,022`; line 113 S4 charge 282,319,872. `build.stderr.log:5` `TOKEN_BUILD_BUDGET ... scratch_peak_bytes=429,207,988,552 peak_stage=S3 ... projected_wall_s=34758`.

### W131 comparison (old token path)
`100gb-build-w131/logs/build/w131_100gb_build.stderr.log:112`:
- `wall_s=15742.481`, `tokenize_ms=3022245.63` (3,022s), `expansion_total_ms=11713682.32` (11,714s), `expansion_ms=5233632.71` (5,233s), `s4_wavelet_ms=380781.48` (381s), `s4_decode_ms=252789.60` (253s), `s4_lf_ms=5107618.88` (5,108s), `pack_ms=142890.42`, `index_validation_ms=101129.25`.
- `metrics.json`: wall 15,743.366s, cpu_pct 616%, user 87,251.23s, sys 9,879.36s, max_proc_rss 140,669,088 kB, scratch_peak 265,728,492,708 B, tree_rss 134.15 GiB.

### W118 byte-path comparison
`one-day-combined-100g-w118/metrics/metrics.json`: `avg_cores=94.2608`, `assembly_profile.lanes=256`, `balanced_fold.shards=512`, wall 6,144s (README), out 69,146,841,904 B. `docs/token-path-perf-plan.md:6` records "Byte 100GB W118: 6,144 s, avg ~94 cores".

### LAYERFLAT structural seams
- Constants `xsa/src/symbol_expansion.rs:3316-3364`: `S3_FLAT_PART_BITS=12`, `S3_FLAT_CHUNK_PAYLOAD=64*1024`, `S3_FLAT_CHUNK_HDR=12`, `S3_FLAT_SHARD_BUF=4096`, `S3_FLAT_PART_MAX_REC=32_000_000`, `S3_FLAT_SINGLE_PARENT_REC=262_144`, `S3_FLAT_REC_BYTES=32`, `S3_FLAT_SPOOL_MERGE_BUF=4096`, `S3_FLAT_MAX_LAYERS=640`; `PREFIX_CUTOFF=64` at line 41; `S3_OCC_BLOCK=4096` at 3316.
- Caches: `xsa/src/symbol_expansion.rs:1885-1898` `STREAM_IO_BUF=1MiB`, `S3_CACHE_BLOCK_BYTES=4096`, `S3_CACHE_SHARDS=64`, `S3_Q_CACHE_SLOTS=32768` (~128MB), `S3_QCUR_RING=4` (per-worker 4×4KiB ring) at 3743-3805.
- Resident charge `s3_resident_bytes` at 3382-3415: per-worker `partition_ws = min(n,32M)*32B = 1.024GB`; plus `w * (2*sigma*S3_SORTWS_BYTES_PER_KEY + 4096 + S3_FLAT_SPOOL_MERGE_PER_WORKER_BYTES)`.
- Flat engine: `FlatEngineState` 7129, `process_layer` 7174 (synchronous layer queue), `route_sweep` 7434 (parallel route blocks 1447? `flat_split_route_blocks` at 6274; implicit root range lanes 7496-7608), `flat_route_block` 5474, `flat_phase_a_block` 6663 (`flat_count_range` 6546, `flat_count_loaded` 6390, `flat_count_single` 6459), `flat_phase_b_block` 7036 (`flat_process_loaded_task` 6726, `flat_process_single_task` 6833), `flat_walk_loaded_groups` 6318, `flat_leaf_singleton` 5979, `flat_leaf_multi` 6014, `flat_is_leaf` 6143, `FlatLayerSpool` 5823-5963, `flat_emit_spools` 7844 (single-threaded k-way merge), `flat_expand_and_emit` 7950.
- Serial desc scan: `flat_scan_desc_partitions` 5783-5811 (sequential `for gid in 0..groups`).
- Comparison sorts per layer/task: `recs.sort_unstable_by_key(|r| (r.gid, r.bucket, r.p))` at 6331 (phase A/B walk) and `recs.sort_unstable_by_key(|r| r.p)` at 6794 (phase B restore order).
- Hole punching: `punch_file_range` 4554-4567; per-frame in `FlatRouteReader::load_chunk` 4828-4847 and `FlatBucketReader::load_chunk` 4922-4941; 1MiB-granular in `FlatShardReader::ensure_bytes` 5269-5300; `set_punch` 5262.
- Chunk writer syscalls: `FlatChunkWriter::flush_stream` 4654-4682 issues up to 3 `write_all_at` per 64KiB frame (12B header, payload, 8B tail link).
- Route record encoding: `encode_route_rec` 4730, `decode_route_slice` 4752; record carries `bucket u16 + delta varint + low (w_low bytes) + prev_sym (sym_w=3B)`; `prev_sym` is only `Q[p-1]` (`QCursor::prev_of` 3743-3805).
- S4: `S4_MAX_WORKERS=32` at 2332, `s4_default_stripe_syms` 2358, `s4_resident_charge_bytes` 2338; `verify_decoded_bwt_streaming` 3234 (LF extent/walk removed, `s4_lf_ms` always 0, field 1049).
- `bounded.rs:315-383 charge_stage_ledger`: `q_col=64+4N`, `flat_route=64+10N`, `flat_spool=64+3.25N`, `flat_phase = max(prelude, q_col+flat_route+flat_spool+samples+bitmap+docs)`; at N=24.511B = 429.2GB (matches log line 5). `bounded.rs:95-113` wall constants still labeled "W126 streaming S3" (expansion 158+242 ns/sym, verify 289 ns/sym).

## Architecture
W9 runs the single unconditional generic `SymbolTape -> PFP -> S3-LAYERFLAT -> S4 wavelet/decode -> S5 pack` path (`token_build.rs:1600` -> `build_generic_global_index_with_profile` `symbol_expansion.rs:8704`). The S3 engine starts from an implicit root shard of **all N=24,511,432,687 positions** and repeatedly distributes active records by 8-9-bit prefix digits through per-layer route files/partition blocks until a position is a singleton or reaches `PREFIX_CUTOFF=64`; leaves emit BWT symbols + SA samples into per-block rank-ordered spools, and one final k-way merge emits the exact BWT. W131 ran the pre-LAYERFLAT S3 engine (`expansion_ms=5233s`) plus an LF-extent/walk S4 step (`s4_lf_ms=5108s`) that commit `98bc193c` replaced with streaming BWT digest verification.

## Start Here
Open `/home/erikg/sxgc/xsa/src/symbol_expansion.rs` at `process_layer` (line 7174) and `route_sweep` (line 7434), then `flat_count_single`/`flat_process_single_task` (6459/6833), the two `sort_unstable_by_key` calls (6331, 6794), and `flat_emit_spools` (7844). The dominant cost is S3-LAYERFLAT's per-layer multi-pass external routing plus a single-parent serial path; worker dial and syscall/sort/pass reduction are the highest-leverage fixes.

---

# Performance audit: W9 100GB S3-LAYERFLAT vs W131 token path vs W118 byte path

## 1. Time breakdown (measured)
Total wall 45,676s (12h41m). Source: `build.stderr.log:114` + `logs/time_v.txt`.

| Stage | W9 wall (s) | % W9 | W131 wall (s) | % W131 | Delta (s) |
|---|---:|---:|---:|---:|---:|
| S1 tokenize | 3,222 | 7.1% | 3,022 | 19.2% | +200 |
| S3 expansion (`expansion_ms`) | **39,912** | **87.4%** | **5,233** | 33.2% | **+34,679** |
| S4 wavelet | 403 | 0.9% | 381 | 2.4% | +22 |
| S4 decode/verify | 375 | 0.8% | 253 | 1.6% | +122 |
| S4 LF extent+walk (`s4_lf_ms`) | **0** | 0% | **5,108** | 32.4% | **−5,108** |
| S5 pack | 148 | 0.3% | 143 | 0.9% | +5 |
| S6 validation | 122 | 0.3% | 101 | 0.6% | +21 |
| S2 + S3 prelude + S1 residual + misc | ~849 | 1.9% | ~762 | 4.8% | +87 |
| **Wall** | **45,676** | | **15,742** | | **+29,934** |

- Net slowdown is entirely S3-LAYERFLAT: the LAYERFLAT engine is **7.6× slower in S3 wall** (`39,912` vs `5,233s`), which more than cancels the **5,108s LF-walk elimination** from commit `98bc193c`.
- Per-symbol: W9 total 1,864 ns/sym, W131 642 ns/sym; W9 S3 alone 1,628 ns/sym vs W131 S3 213 ns/sym. W118 byte path = 254 ns/sym wall (`docs/token-path-perf-plan.md:6`, 6,144s/24.185B chi distinct).
- Ladder consistency (`1tb-wave5..8` READMEs): 100MB 37.8s → 1GB 377.3s → 10GB 3,498.6s → 100GB 45,679s. 100GB is 13.05× the 10GB wall / 10× symbols (mild superlinearity; also higher host load). Per-symbol total stays ~1.42–1.86 µs across 1–100GB, so this is not a cgroup cliff; it is the algorithm's normal throughput.

## 2. Occupancy (CPU cores vs configured 16 vs host load)
- Configured `-j 16` (`command.json`, `gates/token_space_xstk2_100gb_w9_layerflat.py:250`; S1 lanes=16, S3 workers=16, PFP workers=16 in `build.stderr.log:2,3,112`).
- W9 measured total CPU = 299,025 user + 139,562 sys = **438,587 CPU-s over 45,676s = 9.60 avg cores** (60% of the 16 dial; `logs/time_v.txt`).
- W131 total CPU = 87,251 + 9,879 = **97,130 CPU-s over 15,742s = 6.17 avg cores**, but its profile is skewed by 5,108s of single-core LF walk (`s4_lf_ms`); during S3 only it ran ~8–11 cores. W131-P5 measured the older engine at ~10 cores on 16 (host load 110–122) and documented the unconfigured rayon global pool finding (`w131-p5-profiler/README.md` §3.2).
- Host is heavily shared: W9 `loadavg` monitor `load1` min 47.5, median 92.6, mean 116.0, max 411.1; 163/738 samples >150 (`monitor.jsonl`; start 77.7→end 140.8 in `build_record.json`). W118 on the same 256-CPU host got **avg_cores 94.26** using 256 assembly lanes and 512 ranges (`w118 metrics.json`), proving the host can deliver ~94 cores when the build exposes that parallelism.
- Therefore W9's 9.6 cores is a **concurrency ceiling**, not host inability: the S3 layer-synchronous pipeline only exposes ≤16 blocks and has substantial serial sections (root single-parent path, per-layer desc scan, final spool merge). Estimated stage split of W9 CPU (from W131-INT per-symbol S1 scaling and measured S4): S1 ≈ 36k CPU-s (~11 cores), S4 ≈ 10–15k, S2 ≈ 5–10k, leaving **S3 ≈ 383k CPU-s (~9.6 cores over 39,912s)**.
- Critical comparison: W9 total CPU 438.6k CPU-s vs W118 byte total **~579k CPU-s (94.26×6,144)**. W9 actually uses **~24% less total CPU** than the byte path; it is 7× slower in wall only because it averages 9.6 cores vs 94.3. Relative to W131's token path, however, W9 S3 burns ~8–9× more CPU-s (≈383k vs ≈44k), so LAYERFLAT is both intrinsically more work **and** under-parallelized.

## 3. Per-layer pass and IO amplification
Each LAYERFLAT layer over active records performs (all in `xsa/src/symbol_expansion.rs`):
1. `route_sweep` (7434) reads active child shards (`FlatShardReader`, 4KiB buffer) and writes route records (bucket+varint delta+low+prev_sym) into partition streams (`flat_route_block` 5474; implicit root also 7496-7608).
2. `flat_phase_a_block` (6663) re-reads route records, loads/sorts them by `(gid,bucket,p)` (`flat_walk_loaded_groups` 6331 or `flat_count_single`/`flat_count_loaded`), counts groups.
3. `flat_phase_b_block` (7036) re-reads route records again, sorts them a second time (`6794` restores p-order), and writes child payload+descriptor extents.
- Startup of each layer also runs a **serial** `flat_scan_desc_partitions` (5783) over all child groups.
- Root layer is the single worst case: `groups=1`, so `flat_partition_geometry` yields 1 partition → `flat_count_range`/`flat_count_single` (source count N > `S3_FLAT_SINGLE_PARENT_REC=262,144` and > `S3_FLAT_PART_MAX_REC=32M`) → `flat_process_single_task` (6833) performs **serial** bucket-count, bucket rewrite, and a serial k-way heap merge over ~392 bucket streams **for all N=24.5B positions**. Large single parent groups at later stages take the same serial path.
- Pass count: the dominant early positions traverse ~4–6 digit stages (2 stages per depth, ~17 bits/depth). Each stage is approximately 2 route reads + 2 sorts + 1 child write, i.e. ~4–5× the record volume per stage. With N=24.5B active records on the heavily populated layers this is **hundreds of billions of record operations**; the measured 383k S3 CPU-s (~1.3e15 cycles) implies ~4–5k cycles per record over the run.
- IO amplification: monitor `scratch_logical_bytes` peaks at **1.559 TB** (`monitor.jsonl` t=15,911s) while `scratch_allocated_bytes` peaks at **443.9 GB** (t=15,665s), a **3.5× live-vs-written ratio** from hole-punching. Summed logical extent volume (~1.56TB) is ~25× the 62GB output and ~16× the 100GB raw input. Can't directly attribute per-file route bytes from logs, but the ledger shows why: `flat_route=10N=245GB` and `flat_spool=3.25N=80GB` in `bounded.rs:350-352` (`docs/resource-policy.md:59-65`), matching the projected S3 peak of **429.2GB** (`build.stderr.log:5`, actual 443.9GB, +3.2%).
- Syscall inflation is the footprint of this pass structure: 139,562s sys time (14.1× W131's 9,879s), 229.2M voluntary context switches (6.6× W131's 34.7M), 4.77B minor faults (3.6×). Concretely:
  - `FlatChunkWriter::flush_stream` (4654) issues up to **3 `pwrite`s per 64KiB frame** (header, payload, tail-link).
  - `FlatRouteReader::load_chunk` (4844) and `FlatBucketReader::load_chunk` (4938) call **`fallocate(PUNCH_HOLE)` once per 64KiB frame**, i.e. potentially ~15–25M hole-punch syscalls over ~1–1.5TB of route reads; `FlatShardReader::ensure_bytes` (5291) punches every ≥1MiB.
  - Route readers 4KiB shard buffer + 64KiB chunk preads; `QSource` route cursor uses only a 4×4KiB ring per worker (`S3_QCUR_RING`, 3743).

## 4. Route records, spool bytes, sparse logical vs allocated
- `flat_route = 64 + 10N = 245.1GB` is the largest S3 scratch term (57% of the 429.2GB ledger). Per-record encoding (`encode_route_rec` 4730) carries `bucket u16`, delta varint, `low` `w_low` bytes, and `prev_sym` **3 bytes**, for ~7–13B/record. The 10B/record bound is conservative and is reached on early layers.
- `flat_spool = 64 + 3.25N = 79.7GB` = 3B/symbol BWT payload + 0.25N samples/descriptor allowance. This is near-fundamental (it is the output rank order + samples), but it accumulates across ~2,032 spool files (`scratch_files=6096` = ~2,032 spools × 3 files `ld/ls/la`; `FlatLayerSpool` 5823 creates 3 files each) and is merged only at the end.
- `q_col=4N=98.0GB` (the Q column; `QSource` width from `col_width_for(100279)=3B` actually ~73.5GB file + header; projection uses 4N conservative) stays resident on nvme2 for the entire S3.
- Sparse behavior: `punch_file_range` (4554) with `FALLOC_FL_PUNCH_HOLE|KEEP_SIZE` keeps live allocated bytes roughly bounded by the 429GB ledger; measured alloc peak 443.9GB vs logical 1.559TB. `docs/resource-policy.md:62-66` documents the one intentional exception: shards read concurrently by >1 dense-id route block get `set_punch(false)` (5262; `span_overlaps[si] <= 1` at 7710-7720), so they remain live until layer end. At 100GB this is fine in aggregate; at 1TB the projected 4.29TB ledger leaves only ~107GB free headroom on nvme2 (`1tb-wave5` README), so any route-width reduction is high-value.

## 5. cgroup page-cache/file vs anon
- `build_record.json cgroup_final.memory.stat_selected`: `anon=5.22GB`, `file=220.68GB` (page cache), `pgfault=4.77B`, `pgmajfault=1.57M`, `workingset_refault_file=98.24M`, `workingset_refault_anon=0`.
- `memory.peak=450.29GB` (419.3GiB) is far below `memory.high=480GiB`/`memory.max=512GiB`; `memory.events` shows `max 0; oom 0; oom_kill 0`; `memory.pressure total=49.76s` (~0.11% of wall). So the cgroup did **not** throttle wall time; the 512GiB cap only bounds page cache and is not the slowdown cause. The large `file`/refault numbers reflect scratch extents (Q column + route/spool files) cycling through page cache, which is expected for this streaming design (`docs/resource-policy.md:113-118` caveat). `tree_rss_kb` peak 136.1GB (129.8GiB) is mostly S3 resident structures (Q cache + occ prefix + succ + per-worker partition workspaces; `TOKEN_SPACE_EXPANSION_RESIDENT charge_bytes=33.8GB` is a subset projection) plus mapped extents; `xsa_rss` peak 71.5GB.

## 6. Serial phases and parallel block balancing
Serial or poorly-parallel sections inside S3:
- **Root/single-parent path** (see §3): `flat_count_single` (6459) + `flat_process_single_task` (6833) are single-threaded per parent, and the root has exactly one parent. This is the largest structural serialization; it also limits benefit from raising `-j`.
- **Per-layer `flat_scan_desc_partitions`** (5783) scans all `groups` descriptors sequentially (~395M? scale dependent) on every layer.
- **Layer-synchronous loop**: `process_layer` (7174) executes layers one at a time; early layers have many records but deep layers have few, so parallel width shrinks (`flat_split_part_blocks` 6251 and `flat_split_route_blocks` 6274 cap lanes to `min(parts, workers)` and to block count; parts with 1 group run on 1 block).
- **Final spool merge**: `flat_emit_spools` (7844) is a single-threaded k-way heap over up to ~2,032 spool files, doing per-symbol `sym` reads and sequential SHA/counts/BWT emission over N=24.5B symbols. Monitor shows the number of spool files only drops at t≈44,462s (from 6,096 to 34), so the last ~1.0–1.5ks of expansion includes this serial merge. At 1TB it would be ~10× larger (multi-hour serial).
- **S2 PFP**: L1 parse is `workers=1` (`build.stderr.log:8`) but only ~131s wall; lift is parallel (`PFP_LIFT_LANES` waves 1-61, total 496s, `expand_lanes_max=6`). Not dominant.
- Parallel balancing: `flat_split_part_blocks` targets equal `count` per block, but 16-way block assignment over dense-id groups can be imbalanced when one group dominates a partition; fixed 16 lanes + one layer at a time leaves cores idle on deep layers and during serial phases. This matches the observed ~9.6 avg cores (the 16-lane ceiling is further reduced by host contention and serial work).

## 7. Scratch hole-punching, cache sizes, worker dial sensitivity
- **Hole-punching**: effective for footprint (3.5× logical/alloc), but granularity is excessive: route/bucket readers punch every 64KiB frame (4844, 4938), incurring one `fallocate` per frame and inode-lock contention when up to 16 blocks read one route file; shard readers punch every ≥1MiB (5291). Aggregating punches (per block/layer end, or ≥4–16MiB) and/or relying on the existing end-of-layer `remove_file` (7380-7385) is a safe syscall reduction. Note: punching happens in phase B only for route files (phase A uses `punch=false`, 6407), so ordering is safe, but batching preserves that discipline.
- **Cache sizes**: Q column 98GB vs `S3_Q_CACHE_SLOTS=32768`×4KiB ≈128MB direct-mapped shared cache (1892-1898) used by leaf `fill`; route `QCursor` has only 4×4KiB per worker (3743-3805). Given each block visits p in ascending order, a larger sequential cursor ring (e.g. 256KiB–1MiB) can cut `pread`/page-fault pressure modestly, but Q is page-cache-backed so the gain is mostly syscall/fault overhead, not DRAM. `S3_FLAT_CHUNK_PAYLOAD=64KiB` (3345) drives syscall count; larger payloads trade memory (4096 parts × payload) for fewer frames. `S3_FLAT_SHARD_BUF=4096` (3348) is small for sequential reads and forces frequent `ensure_bytes` + punch checks.
- **Worker dial**: `-j` flows to S1 lanes (subject to 16GiB credit via `s1_parallel_plan`, `token_build.rs:1405`), PFP helpers (`run_pfp_chain` workers 1..=256, `symbol_expansion.rs:773`), S3 `ctx.workers` (block splits at 7225/7496/7702), and S4 stripes (capped `S4_MAX_WORKERS=32`, 2332). S3 resident charge scales **+~1.024GB/worker** (`s3_resident_bytes` 3382: `w*min(n,32M)*32B` + `w*spool_merge_readers`), so at w=16 charge 33.8GB, w=64 ≈ 82GB, w=128 ≈ 148GB, w=256 ≈ 280GB (under 512GiB cgroup but tree RSS grows accordingly). S4 stripes cap at 32 regardless of `-j>32`. S1 lanes: current 16 lanes declare 9.79GB (`build.stderr.log:2`) of 16GiB credit; raising lanes is bounded by window credit. W131-P5 already found that pre-W131 code left the rayon global pool unconfigured; current code uses scoped threads (`std::thread::scope`) in processes, so raising `-j` directly raises S3 block width (no 256-thread pool issue in LAYERFLAT paths).

## 8. W118 range-native parallelism/boundary fragments vs LAYERFLAT
- W118 byte path (`w118 metrics.json`): 512 ranges, 256 assembly lanes, 512 `balanced_fold` shards, `chi_layout` 369,287 chunks and 24.19B `chi` distinct symbols; it achieves **94.26 avg cores** and 6,144s wall. Boundary correctness is handled by exact per-range fragments/carries (`carries` 512 files, `full_carry_any=false`, `writer_carry_any=false`) and a balanced fold of 511 merges.
- LAYERFLAT token path is a single global MSD over one implicit root (`exec_range_ranks=0`, `build.stderr.log:6,114`), with per-layer dense-id partitioning capped by `-j16`; there are no semantic shards (correct under the one-path law) but also no execution-only range parallelism like W118's 256 lanes/512 ranges.
- Both process ~24.2–24.5B symbols; W9 uses comparable or less total CPU than W118 (~439k vs ~579k CPU-s) but gets ~10× fewer cores. The architectural direction is to borrow W118's **execution-only internal chunk ranges / boundary carries** inside the generic `SymbolTape` pipeline (already listed as design-only in `docs/token-path-perf-plan.md` item 6 and `docs/symbol-tape-path-unification.md`) without creating semantic shards or changing `logical_index_sha256`/range directory.

## 9. Prioritized optimization candidates
Estimates are projections anchored to the measured 39,912s S3 wall / ~383k S3 CPU-s / 444GB scratch peak, unless marked measured. Exactness risk is relative to the pinned logical index (`12928f05…`), token stream/count digests, and container layout.

### Tier 1 — immediate, low-risk, high leverage (no format/algorithm change)
1. **Batch chunk writes and aggregate hole-punching (syscall reduction).**
   - Seams: `FlatChunkWriter::flush_stream` (4654-4682; combine header+payload in one buffer, defer/coalesce tail links), `FlatRouteReader::load_chunk` (4844), `FlatBucketReader::load_chunk` (4938), `FlatShardReader::ensure_bytes` (5291), `punch_file_range` (4554); optionally increase `S3_FLAT_CHUNK_PAYLOAD` (3345) and `S3_FLAT_SHARD_BUF` (3348).
   - Expected: sys time 139.6ks down ~40–60% (tens of thousands CPU-s); fewer context switches; S3 wall −10–20% (~4–8ks) and lower variance; scratch unchanged (bytes identical). At 1TB this prevents syscall overhead from dominating multi-day wall.
   - Risk: very low (file contents/record order unchanged; only write/punch scheduling). Need exact A3/100MB/1GB/10GB pins + `strace -c`/profiler syscall counts at 100MB/1GB. Measure: 100MB & 1GB `rchar/wchar`, sys time, `fallocate`/`pwrite` counts, exact pins.
2. **Replace per-task comparison sorts with linear grouping in phase A/B.**
   - Seams: two `sort_unstable_by_key` calls at 6331 (`(gid,bucket,p)`) and 6794 (`p`); implement counting/radix grouping by `gid` then `bucket` preserving p-order (p is unique → total order), or two-pass count+scatter in `flat_count_loaded`/`flat_process_loaded_task` (6390/6726) eliminating the second sort.
   - Expected: sort is a major CPU component of the ~383k S3 CPU-s (old engine profiling had sort ~60% of S3 at 100MB, `w131-p3` README); expect −25–40% S3 CPU (~90–150k CPU-s), translating to −10–15ks wall at current occupancy (more once occupancy rises). Scratch/occupancy unchanged.
   - Risk: medium-low; output order is uniquely determined, but must prove linear grouping produces identical `(gid,bucket,p)` order and preserve strict-order/leaf checks. Measure 100MB/1GB instrumented sort-vs-non-sort stage timing; verify all pins and range invariance.
3. **Raise the worker dial within the resident credit (`-j` 64/128) and S4/S1 dials.**
   - Seams: `token_build.rs:130,1603` (`threads`), `run_pfp_chain` (773), S3 `ctx.workers` (7225/7496/7702), `S4_MAX_WORKERS` (2332), `plan_s1_parallel` (1405), `s3_resident_bytes` (3382).
   - Expected: S3 occupancy from ~9.6 to ~25–40 cores on this host → S3 wall ~18–25ks (subject to serial root/merge fractions; see Tier 2). S4 cap 32→64 can trim ~150–300s; S1 lanes 16→~32 can trim tokenize 3,222s→~1,500–2,000s. Scratch +~0.05–0.12TB resident (not scratch files); tree RSS 33.8GB→~82–148GB (OK under 512GiB, must retain cgroup telemetry).
   - Risk: low for exactness (order is worker-count invariant; existing tests cover workers 2/3, A3/100MB/1GB/10GB pins); risk is memory/cgroup: verify `memory.peak` and `TOKEN_SPACE_EXPANSION_RESIDENT` at each dial. Measure 100MB/1GB/10GB at `-j16/32/64/128` with `token_path_stage_profiler.py` (occupancy, resident charge, wall, loadavg).
4. **Slim route records by dropping redundant `prev_sym` from every layer.**
   - Seams: `encode_route_rec`/`decode_route_slice` (4730/4752), `FlatRouteRec.prev_sym`, `route_sweep`/`flat_route_block` (7434/5474), leaf emission `flat_leaf_singleton`/`flat_leaf_multi` (5979/6014) recomputing BWT symbol as `Q[p-1]` at emit (identically from `QSource`/`QCursor::prev_of` 3743), `Eof` ordering still by `(succ,p)`.
   - Expected: route width ~10B→~7B (−30%); S3 scratch peak 429→~356GB (−17%); 100GB allocated peak ~444→~370GB; 1TB projection 4.29TB→~3.55TB (free headroom 107GB→~850GB, critical for 1TB); route IO/syscall volume −30%; wall −5–10% plus less page-cache pressure.
   - Risk: medium (must prove recomputed `Q[p-1]` equals carried value at every leaf and preserve exact BWT/sample/count order); keep `sym_prev` carry only where genuinely needed. Measure 100MB/1GB/10GB exact pins + alloc scratch peak vs projected ledger.

### Tier 2 — structural parallelism inside the existing engine
5. **Parallelize the single-parent/root distribution by position ranges with prefix counts.**
   - Seams: `flat_count_range` (6546), `flat_count_single` (6459), `flat_process_single_task` (6833), root path in `route_sweep` (7496-7608), `flat_phase_b_block` (7036). Split a huge parent into contiguous p-blocks, count buckets per block in parallel, prefix-scan to assign dense child bases/sibling offsets in exact `(gid,bucket,p)` order, scatter to per-bucket streams in parallel (execution-only chunks), then feed existing child writers.
   - Expected: removes the largest serial S3 component (root alone is ~4 serial passes over 24.5B records + heap merge). Plausible −20–35% S3 wall (~8–14ks) and is a prerequisite for `-j>16` scaling; also makes Amdahl limit much higher. Occupancy rises.
   - Risk: medium-high (dense-id base math, exact cross-partition duplicate/strict-order checks, `perm` bitmap uniqueness). Must add unit tests comparing workers=1 vs N on a synthetic single huge parent and preserve all strict-order refusals. Measure 1GB/10GB single-parent phase timing; verify A3/100MB/1GB/10GB pins.
6. **Parallelize the final spool merge.**
   - Seam: `flat_emit_spools` (7844), `FlatSpoolInfo`/`FlatLayerSpool` (5816/5823). Partition output ranks into P blocks; each worker merges only spool runs intersecting its block at exact global offsets (BWT bytes/samples), accumulate per-block counts and reduce, compute BWT SHA-256 over the exact final bytes (sequential pass over the BWT file or chunked exact digest ordering). Keep exact rank-hole checks.
   - Expected: ~0.5–1.5ks at 100GB, scaling to multi-hour at 1TB; current serial merge likely ~0.7–1.5ks (monitor files drop at t≈44,462s). Scratch unchanged.
   - Risk: medium (SHA must be over exact rank-ordered bytes; sample/BWT write offsets; no dropped checks). Measure 10GB spool-merge duration with profiler; verify pins.

### Tier 3 — architectural unification (needed to approach W118-class wall)
7. **Fuse route sweep + count + process and adopt execution-only internal chunk ranges / boundary carries.**
   - Seams: `process_layer` (7174), `route_sweep` (7434), phase A/B (6663/7036), `FlatChunkWriter`/reader chain, and existing generic pipeline `build_generic_global_index_with_profile` (8704). Use W118-style range-native internal chunks (execution-only, prefix-scan carries) so a single global N can be processed by many lanes; eliminate the separate route extent/pass by carrying counts during the sweep; remove the per-layer 2× route re-read and double sort entirely.
   - Expected: reduce S3 passes from ~4–5 per record-stage to ~1–2; combined with 128–256 lane execution, target S3 wall <10ks and total approaching W118's 6.1ks (plus S1/S4). Scratch drops because route extents largely disappear (projection maybe ≤2.5N+Q+spool). This is the only path to multi-hour 1TB builds.
   - Risk: high — must preserve one unconditional generic path, no semantic shards, no threshold/codec chooser, exact `logical_index_sha256`, range invariance, refusals, and all pins. Needs dedicated design/Lean/guard work per `docs/symbol-tape-path-unification.md`; do not implement as a quick patch. Measure on 100MB/1GB/10GB ladder before any 100GB claim.

### Non-candidates / small items
- Raise `S4_MAX_WORKERS` (2332) to 64 within S4 16GiB credit and retune S4 stripes (2358): minor (~0.2–0.3ks at 100GB) but trivial.
- Q cache tuning (1892-1898, 3743): small wall benefit; measure pread/fault counts first.
- Wall-model constants in `bounded.rs:95-113` are stale ("W126 streaming S3") and under-project LAYERFLAT wall (projected 34,758s vs actual 45,676s); update telemetry constants only (no refusal semantics) after calibration.

## 10. Ordered experiment/optimization plan
**Stage 0 — Measure before editing (read-only, bounded; no 100GB rerun).**
- Run `gates/token_path_stage_profiler.py build` on 100MB and 1GB (and optionally 10GB) at `-j16/32/64` on the current binary; record wall, occupancy, user/sys CPU, rchar/wchar, minor/major faults, context switches, corrected scratch union (`token_path_stage_profiler.py:1-70,440-540`).
- Run `strace -c -f` (or perf stat) on the 100MB build to count `fallocate`, `pwrite`, `pread`; add temporary diagnostic timers (or use a debug build) for root/single-parent, desc scan, sort, merge, and punch to get exact serial fractions.
- Targets/metrics: establish (a) serial fraction of S3 wall, (b) syscall counts per stage, (c) occupancy scaling from 16→64, (d) scratch alloc/logical vs 429GB projection. Gate: no product source change; exact 100MB pin `39bf09c4…`, 1GB `bd051d5a…`, 10GB `9b8e8748…`; work under allowed nvme roots; record host loadavg (median ~90, mean ~116).
**Stage 1 — Safe immediate wins (Tier 1 #1 + #2 + #4).**
- Implement batched writes/punch aggregation, linear grouping replacing sorts, and `prev_sym` recompute. Land independently if possible to attribute.
- Validate exact pins at A3/100MB/1GB/10GB + range invariance + guard; compare scratch alloc peak to projection. Target: S3 CPU −40–60%, sys time −40–60%, scratch peak −15–20%, 10GB wall ≤2,500s (from 3,499s), 100GB projected wall ≤28–32ks at `-j16`.
**Stage 2 — Worker dial and memory envelope (Tier 1 #3).**
- Benchmark `-j16/32/64/128` on 100MB/1GB/10GB after Stage 1; record `TOKEN_SPACE_EXPANSION_RESIDENT`, `tree_rss_kb`, `memory.peak`.
- Target: S3 occupancy ≥24–32 cores at `-j64` (subject to serial fraction), resident ≤~120GB, tree RSS ≤~200GB, no OOM/max events; 10GB wall ≤1,800s; re-validate exact pins at w=1/4/16/64.
**Stage 3 — Parallel single-parent and spool merge (Tier 2 #5 + #6).**
- Do root/single-parent range parallelization first; measure 1GB/10GB single-parent wall. Then parallel spool merge.
- Target: S3 serial fraction <15%; S3 wall at 10GB ≤1,200s; merge ≤10% of expansion; exact pins preserved.
**Stage 4 — Architectural convergence experiment (Tier 3 #7).**
- Prototype execution-only internal chunk ranges / boundary carries on the generic pipeline in an isolated worktree (per one-path law); target 10GB occupancy ≥64 cores and 100GB projected wall <12ks (approaching W118's 6.1ks + S1/S4).
- Gate before any 100GB launch: fresh 100GB gate with 512GiB cgroup, exact W130/W131 logical/token-stream/count digests, no max/oom events, memory pressure monitored, scratch free-space 110% margin re-checked (especially if route width changes the 1TB projection).

## 11. Key risks/open questions
- **One-path law**: every change must remain in the unconditional generic `SymbolTape`/LAYERFLAT path; no alphabet/scale threshold, alternate codec, env gate, or semantic shard (`docs/symbol-tape-path-unification.md`, `docs/token-path-perf-plan.md`). Execution-only internal chunks must never enter `exec_range_dir` or the logical digest.
- **Exactness pins**: W9 logical `12928f05…`, token stream `41f9c78d…`, counts `e37036f2…`, W131/W130 container parity; A3 `69fb6de6…`; 100MB token `39bf09c4…`; 10GB `9b8e8748…`; 1GB ladder `bd051d5a…`. Every Stage 1–3 change needs fresh ladder verification.
- **cgroup/page-cache**: not a wall bottleneck here (49.8s pressure, ~0 events), but at 1TB the 4.29TB scratch ledger + page-cache cap leaves ~107GB free headroom; route-width reduction (Tier 1 #4) is effectively required for 1TB feasibility.
- **Host contention**: load1 mean 116, max 411; wall deltas from bounded ladder runs are contention-sensitive. Always record loadavg and compare per-symbol/CPU-s, not just wall.
- **S4/LF**: `s4_lf_ms` is now always 0; don't reintroduce LF extent work. S4 wavelet/decode is already parallel (403/375s at 100GB) and is not the current bottleneck, but verify S4 credit if raising `S4_MAX_WORKERS`.
- **Open measurement**: per-phase S3 timing (root vs normal layers vs desc scan vs merge) and syscall counts are not in the W9 logs; Stage 0 must capture them before committing to serial-fraction estimates. Also W9's `time_v` "File system inputs/outputs" units (getrusage blocks vs bytes) should be interpreted with the profiler's rchar/wchar rather than over-read.

---

```acceptance-report
{
  "criteriaSatisfied": [
    {
      "id": "criterion-1",
      "status": "satisfied",
      "evidence": "Read-only audit completed; findings written to /home/erikg/.pi/agent/sessions/--home-erikg-sxgc--/subagent-artifacts/outputs/665b7cc3-9e6c-4140-8db0-5e082465c16f/task-2.md with quantified time/occupancy/scratch/cgroup/IO analysis, prioritized candidates, exactness risks, and ordered experiment plan; no edits/builds/large runs/asset mutation."
    }
  ],
  "changedFiles": [],
  "testsAddedOrUpdated": [],
  "commandsRun": [
    {
      "command": "inspected W9 logs/receipts/monitor, W131 and W118 receipts, source seams, and profiler/policy docs (see report citations)",
      "result": "passed",
      "summary": "Extracted W9/W131/W118 stage counters, peak telemetry, and source line references; no build or run executed"
    }
  ],
  "validationOutput": [
    "W9 S3 expansion 39,912s vs W131 5,233s; W131 LF walk 5,108s eliminated; total wall 45,676s vs 15,742s",
    "W9 avg cores 9.60 (438,587 CPU-s / 45,676s) vs W118 avg cores 94.26 (256 lanes); host load1 mean 116 (max 411)",
    "W9 scratch alloc peak 443.9GB vs logical 1.56TB; S3 ledger 429.2GB; cgroup peak 450.3GB, pressure only 49.8s, 0 OOM/max events"
  ],
  "residualRisks": [
    "Per-phase S3 timings (root, layer, desc scan, sort, merge) and syscall counts were not present in W9 logs; must be measured on 100MB/1GB before committing to serial-fraction estimates",
    "Optimization impact numbers are projections anchored to measured CPU/scratch/wall, not new measurements",
    "1TB scratch headroom (~107GB) remains tight until route-record width is reduced"
  ],
  "noStagedFiles": true,
  "diffSummary": "No repository files changed; only the requested audit artifact was written.",
  "reviewFindings": [
    "no blockers for read-only audit; implementation changes require exact-pin ladder validation"
  ],
  "manualNotes": "Report file written at the authoritative output path. Recommendations separate safe immediate wins (syscall/punch batching, linear grouping instead of sorts, prev_sym slimming, worker-dial/S4/S1 tuning) from structural changes (parallel single-parent/root, parallel spool merge) and architectural unification (execution-only chunk ranges / boundary carries). W118 evidence shows host supports ~94 cores; W9 total CPU (438.6k CPU-s) is actually below W118 byte path (~579k CPU-s), so wall is dominated by 9.6-core parallelism ceiling plus LAYERFLAT's extra passes/sorts/syscalls."
}
```
