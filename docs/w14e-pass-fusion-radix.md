# Code Context

## Files Retrieved

1. `TAPE_VISION.md` (lines 1-123) — target one-path SymbolTape/PFP/prefix-free expansion/streaming machine; one-mode/no-stored-bytes/no-cross laws; Pile milestone.
2. `MACHINE_LAW.md` (lines 1-69) — sequential-access law; ~0.6 ms per random 4 KiB page; 100 GB χ/vocab examples; byte-identity gate.
3. `docs/resource-policy.md` (lines 56-84, 164-189, 218-276) — S0 fit/projections, S3-LAYERFLAT ledger and resident charges, W13-D measured ladder, cgroup/page-cache caveat.
4. `xsa/src/symbol_expansion.rs` (lines 3823-3953) — S3-LAYERFLAT constants and `s3_resident_bytes` charge (`S3_FLAT_PART_BITS=12`, chunk/shard sizes, `S3_FLAT_REC_BYTES=24`, `S3_FLAT_LOADED_BYTES=32`, `S3_FLAT_SINGLE_PARENT_REC=262_144`, `S3_FLAT_MAX_LAYERS=640`).
5. `xsa/src/symbol_expansion.rs` (lines 4343-4370, 4819-4905, 5535-5625) — `RunKind`, two-stage Normal bucket schedule, `child_kind_of`, route record bit layout (`bucket_bits + gid_bits + prev_bits` + delta varint).
6. `xsa/src/symbol_expansion.rs` (lines 5263-5397, 6071-6200, 6252-6470) — `FlatChunkWriter`, `FlatShardReader` 8 KiB `ensure_bytes`/4 MiB punch batch, `flat_route_bucket`, `flat_route_block` heap merge and broad-shard filtering.
7. `xsa/src/symbol_expansion.rs` (lines 6644-6675) — serial per-layer `flat_scan_desc_partitions` over all dense groups.
8. `xsa/src/symbol_expansion.rs` (lines 6825-7013) — `flat_perm_set` global atomic bitmap, leaf singleton/multi emission, `flat_is_leaf` (Normal depth>=64 and Emit ignore `leaf_max`).
9. `xsa/src/symbol_expansion.rs` (lines 7015-8166) — partition geometry, `flat_group_order`, `flat_walk_loaded_groups`, `flat_count_loaded`, `flat_count_single`, `flat_count_range`, `flat_phase_a_block`, `flat_process_loaded_task`.
10. `xsa/src/symbol_expansion.rs` (lines 8167-8829) — single-parent leaf emission, parallel p-block scatter, `flat_process_single_task`, `flat_process_single_buckets` serial k-way heap merge, `flat_phase_b_block`.
11. `xsa/src/symbol_expansion.rs` (lines 8876-9700) — `process_layer` synchronous layer queue/barriers and `route_sweep` (implicit root p-ranges and file-shard route blocks).
12. `xsa/src/symbol_expansion.rs` (lines 9770-10510) — final spool scan/merge/digest (`flat_emit_spools`, `flat_hash_bwt_file`) and `flat_expand_and_emit` main loop.
13. `xsa/src/symbol_expansion.rs` (lines 4456-4815) — leaf comparator/`sort_by_succ_p`/`sort_slice` including residual comparator sort and rayon global-pool use.
14. `xsa/src/symbol_expansion.rs` (lines 2270-2560, 4283-4350) — bounded 4 KiB Q cache (32768 slots), `QSource`, 4-block `QCursor`.
15. `xsa/src/bounded.rs` (lines 40-115, 145-180, 315-360, 600-680) — `POSITION_LEAF_MAX=2_097_152`, wall constants, `charge_stage_ledger` (`q_col=4N`, `flat_route=8N`, `flat_spool=3.25N`, samples/bitmap/docs), S1 16 GiB lane plan.
16. `xsa/src/token_build.rs` (lines 480-505, 1410-1445, 1590-1635) — S1 lane planning and generic `build_generic_global_index` entry.
17. `gates/receipts/architecture-b/token-space-index/xstk3-s3-optimization-w13/{README.md,metrics.json}` (README lines 1-42) — W13 A-D summary, 10 GB 2,946.38 s / 23,065 CPU-s / 7.83 cores / scratch 36.79 GB / ledger projections.
18. `/mnt/nvme2n1/erikg/w13d-ladder/10g/10g/logs/build/xstk3_rebuild_10g.stderr.log` (lines 1-2, 8, 45, 47-48, 50, 52-73) — 10 GB W13-D exact stage counters, S1 lanes, merge counters, `/usr/bin/time -v`.
19. `/mnt/nvme2n1/erikg/w13d-ladder/100m/logs/build/100m.stderr.log` (lines 40-42) and `/mnt/nvme2n1/erikg/w13d-ladder/1g/1g/logs/build/xstk3_rebuild_1g.stderr.log` (lines 40-42) — 100 MB/1 GB W13-D stage and merge counters.
20. `/mnt/nvme2n1/erikg/w13d-ladder/10g/10g/build_record.json` — 10 GB monitor samples, peaks, scratch union, `time_v`, ledger lines.
21. `/mnt/nvme2n1/erikg/xstk3-rebuild/100g/logs/build/xstk3_rebuild_100g.stderr.log` (lines 1-3, 105-107, plus `time -v` tail) and `/mnt/nvme2n1/erikg/xstk3-rebuild/100g/build_record.json` — best existing 100 GB run (pre-W13): wall 37,974 s, S3 31,143 s, FS outputs 13.66 TB, scratch allocated 395.95 GB, cgroup peak 416.4 GB.
22. `gates/receipts/architecture-b/token-space-index/xstk3-rebuilds-1g-10g-100g/README.md` (lines 11-46) — 1/10/100 GB ladder and 1 TB free-space gap.
23. `gates/receipts/architecture-b/token-space-index/100gb-build-w9-layerflat/{README.md,build_metrics.json}` and `gates/receipts/architecture-b/token-space-index/w10-unification-efficiency-scouts/w9-efficiency-audit.md` — W9 100 GB breakdown, W118 94-core comparison, W10 candidate history.
24. `/mnt/nvme2n1/erikg/w10-layerflat-perf/{final-100m-j16,final-100m-j64,final-1g-j16,final-1g-j64}/summary.json` and `/mnt/nvme2n1/erikg/w10-layerflat-perf/strace-final-j16/strace_c.txt` — W10 worker-dial and syscall evidence.
25. `/mnt/nvme2n1/erikg/w131-p5-w14a-base/100m-j{16,32,64,128}/record.json` (preliminary on-disk sweep, records `checked_ok=true`, host load ~83–121, created while this scout ran; not a committed receipt) — current-binary 100 MB worker-fanout corroboration.

## Key Code

### Layer geometry and route width (current W13-D)

`xsa/src/symbol_expansion.rs:4343-4370`:

```rust
enum RunKind { Normal { depth: u64, stage: u8 }, Eof { stage: u8, depth: u64 }, Emit }
fn layer_nbuckets(kind: &RunKind, sigma: u32) -> Result<usize> {
    match kind {
        RunKind::Normal { stage, .. } => {
            if *stage == 0 { Ok(1 + (((sigma.saturating_sub(1)) >> 8) as usize + 1)) } // 393 for sigma=100279
            else { Ok(1 + 256) }                                                      // 257
        }
        RunKind::Eof { .. } => Ok(256),
        RunKind::Emit => bail!(...),
    }
}
```

`xsa/src/symbol_expansion.rs:4823-4868`: `Normal{st,0}` splits one 17-bit token into high 9 bits (plus bucket 0 = window end/Eof) and `Normal{st,1}` splits the low 8 bits, then depth+1. Thus **one token symbol = two Normal layers**; `PREFIX_CUTOFF=64` gives 64 depths × 2 = **128 Normal layers**, plus sparse Eof byte layers (`succ_bytes=4` at 10 GB/100 GB because m=79.4 M/792 M < 2^32; `succ_bytes=5` at 1 TB m=7.925 B). `Emit` is a leaf.

`xsa/src/symbol_expansion.rs:5535-5625`: route record = leading delta-p varint + bit-packed fixed fields `(bucket u16, gid low bits, prev_sym 17 bits)`, `fixed_bytes = ceil((bucket_bits+gid_bits+17)/8)`. `bucket_bits=9` for Normal (8 Eof); `gid_bits=shift=bits(groups-1)-min(12,bits)` when `parts=2^pb`; delta varint is 1–5 B. Early layers are ~4–6 B/record, deep layers ~8–10 B/record; ledger charges **8 B/active record** (`bounded.rs:352`).

### Per-layer pass structure

`process_layer` (`symbol_expansion.rs:8876-9149`) is synchronous:

1. `route_sweep` (`9150`) reads active shards in ascending p, computes `bucket` from `Q[p+depth]` (or successor byte for Eof) and `prev_sym=Q[p-1]`, writes p-ordered route records to `parts_alloc` dense-id partitions.
2. `flat_scan_desc_partitions` (`6644-6675`) serially walks all dense groups to build block-boundary `(offset, prev_end)`.
3. Phase A (`flat_phase_a_block` `7967-8031`; `flat_count_range/loaded/single` `7435-7966`) re-reads route, groups by `(gid,bucket,p)` (`flat_group_order` `7216-7353`), computes per-block child-kind summaries.
4. Phase B (`flat_phase_b_block` `8736-8829`) re-reads route **again** (or split files), repeats grouping, emits leaves to `FlatLayerSpool`, and writes p-ordered active child payload shards `(delta,gid)` via `FlatChildWriter` (`5910-6040`) plus descriptor extents.
5. After the layer, route, old active payload, split files and old descriptors are removed (`process_layer` end).

Every active record-layer therefore costs roughly: **1 active-payload read (route sweep) + 1 route write + 2 route reads + 1 active-payload write** (~30–40 B encoded) plus hole-punch `fallocate`s. Single-parent huge groups add extra bucket streams (~2–6 B write+read) and the root adds a broad child shard.

### Serial single-parent heap merge and broad-shard read amplification

`flat_process_single_buckets` (`symbol_expansion.rs:8167-8340`) loads leaf buckets, then for active buckets builds one `FlatBucketReader` per bucket, a `BinaryHeap` of up to ~393 entries, and **single-threadedly** pops/pushes every parent record to write p-ordered child payload (`children[ci].write_record`). The earlier p-block count/scatter (`flat_count_single` `7652`, `flat_process_single_task` `8510`, `flat_scatter_pblock` `8335`) is parallel; the N-record heap merge is not.

`flat_route_block` (`6318-6470`) merges only shards overlapping its dense-gid block, but `flat_shard_next_in_range` (`~6290`) scans a `FlatShardReader` record-by-record and **skips** records outside `[glo,ghi)`. When one shard spans all child gids (root child has ~391 groups in one shard), every one of 16 route blocks reads the **full** shard and filters 15/16 away: 16× read/decode amplification at depth-0 stage-1. `FlatShardReader::ensure_bytes` (`6112-6144`) reads only `S3_FLAT_SHARD_BUF=8192` bytes per `pread` and punches prefixes in 4 MiB batches; this is the dominant pread count in W10/W13 strace.

### Leaf handling

- `flat_perm_set` (`6825-6838`) does one global atomic `fetch_or` per emitted position into `perm` = `n/64` u64 = `n/8` bytes (306.8 MB at 10 GB, 30.6 GB at 1 TB), in dense-gid/scattered-p order.
- Normal multi leaves exist only at depth 64 (`flat_is_leaf` `7007-7013`: `Normal => count <= 1 || depth >= 64`; ignores `leaf_max`). `flat_leaf_multi` (`6875-6969`) computes `occ_of(p)` by binary search per position, gathers `S3_WINDOW_SYMS=65` Q symbols per position (`ctx.q.fill`), then `sort_slice`/`comparator_sort` (`4649-4795`). Comparisons beyond 65 shared symbols call `ctx.q.get` through the mutexed 4 KiB cache; `sort_slice` uses `rayon::into_par_iter` with no configured pool (global 256-thread pool possible, `xsa/src/symbol_expansion.rs:4720-4750`).
- Eof/Emit leaves call `sort_by_succ_p` (`4561-4590`), whose sort key calls `ctx.succ(view.occ[i])` repeatedly inside `sort_unstable_by_key` (O(k log k) random lookups into `succ`, 635 MB at 10 GB / 63 GB at 1 TB), then verifies by repeating them. Emit is always leaf regardless of count.
- `POSITION_LEAF_MAX=2_097_152` is used in `s3_resident_bytes` as a **single** `leaf_max*384 = 805 MB` workspace, not multiplied by concurrently emitting phase-B blocks, and is not enforced in `flat_is_leaf` for Normal depth 64/Emit.

### S1/S4/worker dial

- `s1_parallel_plan` (`token_build.rs:491-500`; `bounded.rs:642-680`) uses `S1_RSS_CREDIT=16 GiB`; window bytes = `max(4*max_doc*lanes, 32 MiB)` capped by corpus, per-lane tokenizer credit 32 MiB, 64 B/doc-byte in-flight budget. 10 GB log: lanes 16, window 537 MB, declared credit 2.165 GB, tokenize 316.91 s; 100 GB: lanes 16, window 3.05 GB, declared 9.79 GB, tokenize 4,184.56 s.
- S4: `S4_MAX_WORKERS=32`, `s4_resident_charge_bytes = w*16 MiB + w*sigma*8 + 1 MiB` (`symbol_expansion.rs:2842-2855`), stripe plan aligned to `RANK_BLOCK`, wavelet/decode threads `min(stripes,32)` (`3046`, `3579`). 10 GB workers=16 gives S4 charge 282.3 MB; S4 wall 97.39+38.75 s.
- `-j` flows to all stages; W10 1 GB j16 vs j64: wall 274.4 vs 275.7 s, user 1512 vs 2492 s, sys 284 vs 1371 s, max RSS 4.04 vs 10.26 GB, files 6116 vs 24314, tree RSS 3.77 vs 10.31 GB. W14A preliminary 100 MB sweep (not committed): j16 wall 41.66 s, j32 38.97 s (-6.4%, sys +82%, S3 charge 14.42→27.49 GB), j64 47.14 s (+13%, sys +188%, spools 2027→7931), j128 71.15 s (+71%, sys 8.6×, S3 charge 106.7 GB).

## Architecture

```
S1 tokenizer (16 lanes) ──> S.pak/Q.ids (Q column 4B/symbol)
  └─ S2 recursive pfp_parse ids + lift (10 GB ~18.5 s, 100 GB ~779 s)
       └─ S3-LAYERFLAT: root implicit p=0..N-1, then queue of RunKinds
            per layer: route_sweep (p-order, bucket+prev_sym)
                       -> serial desc scan -> phase A count/group
                       -> barrier -> phase B group/payload+leaves
                       -> active payload shards + desc extents; spools accumulate
            final rank-block spool merge (BWT + samples + counts + SHA)
       └─ S4 streaming wavelet (17 levels) + inverse decode verify
       └─ S5 XSTK3 pack -> S6 validation
```

Invariants that every design below must preserve: `Q` is the immutable token tape with one virtual END; leaf rank bases are dense parent rank bases (`pbase`) + sibling-bucket prefix; dense child group order is `(parent dense gid ascending, bucket ascending)`; route and payload streams are strictly ascending `p` within each partition/block with exact delta continuity; leaf spool runs are strictly rank-non-overlapping and cover `[0,N)`; final BWT/sample/count/SHA must match pins; all worker/range boundaries are execution-only and must never enter manifest/logical digest.

## Measurements that frame the problem

### Existing ladder (W13-D binary; 100 GB is pre-W13 W10 build)

| scale | wall s | user s | sys s | CPU-s / avg cores | tokenize s | S3 expansion s | S4 wavelet+decode s | pack/validate s | scratch alloc peak | notes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 100 MB (W13D) | 33.68 | 161.46 | 90.91 | 252.4 / 7.49 | 3.82 | 26.01 (merge 0.548) | 0.740+0.578 | 0.173+0.109 | 0.379 GB | out 62,090,824 B, logical `06529f02…` |
| 1 GB (W13D) | 223.67 | 1,531.83 | 294.49 | 1,826.3 / 8.16 | 28.87 | 172.77 (merge 3.364) | 4.372+4.190 | 1.676+1.105 | 3.892 GB | out 616,934,176 B, logical `19674e31…` |
| 10 GB (W13D) | 2,946.38 | 20,336.16 | 2,728.89 | 23,065.1 / 7.83 | 316.91 | 2,346.15 (merge 80.73) | 97.39+38.75 | 19.60+21.22 | 36.79 GB (alloc) | out 6,200,800,816 B, logical `2238fa53…`; runner scratch union 64.59 GB |
| 100 GB (pre-W13 W10, `f7175baf`) | 37,975.0 | 288,697.9 | 55,967.7 | 344,666 / 9.08 | 4,184.6 | 31,142.7 | 403.1+365.9 | 144.7+106.1 | 395.95 GB (alloc); logical union 1.555 TB | out 61,879,750,720 B; ledger then 428.9 GB (10N route); post-W13 ledger projection 380.94 GB |
| W9 100 GB (pre-W10) | 45,679.4 | 299,025 | 139,562 | 438,587 / 9.60 | 3,222 | 39,912 | 403+375+LF 5,108 | 148+122 | 443.87 GB | FS outputs 13.69 TB (137× input); cgroup peak 450.3 GB |

W118 byte path at 100 GB achieved 6,144 s at 94.26 avg cores on the same 256-core host; current token S3 is not host-limited to ~8 cores.

### 10 GB W13-D exact stage attribution (`stderr.log:50`, file bytes)

`expansion_total_ms=2,500,769.76` = S2 PFP (~18.47 s) + S3 expansion 2,346.15 s + S4 136.15 s. Outer terms: S1 tokenize 316.91 s, pack 19.60 s, validation 21.22 s, residual S1 pre/finish + raw/output SHA + journal ≈87.3 s. Percent of wall 2,945.79 s:

- S3 expansion **79.65%**; S1 tokenize 10.76%; S4 4.62% (3.31+1.32); S2 0.63%; pack+validation 1.39%; S1/hash residual 2.96%.
- Total CPU 23,065.05 s: estimated S1 ≈3,575 CPU-s (316.9 s wall × ~11.3 effective cores vs W131 single-core 3,575 s), S4 ≈1,500 CPU-s (~11 cores vs W131 single-core 1,527 s), S2+pack+validation+residual ≈700–1,000 CPU-s ⇒ **S3 ≈17–18k CPU-s (~75% of total) over 2,346 s ⇒ ~7.4–7.7 cores average in S3**. S1/S4 run ~11 cores, so whole-build average is 7.83.

### Where the 10 GB S3 wall goes (monitor inference)

`/mnt/nvme2n1/erikg/w13d-ladder/10g/10g/build_record.json` monitor samples (2 s) show scratch/extent transitions. Expansion starts after S2 ~t≈394–410 s and ends at merge ~t≈2,746 s (2,346 s total; consistent with `expansion_ms`):

| S3 segment (inferred; ±2–4 s) | t range (s) | wall s | % S3 | code path / monitor evidence |
|---|---:|---:|---:|---|
| Prelude (`succ`/`OccIndex`/L1 retire) + root route write | ~394–419 | 25 | 1.1% | scratch 9.8→22.2 GB = Q(9.82) + root route(12.3 GB =5 B×N); ext flat 32→38 |
| **Root single-parent phase B: parallel scatter + serial bucket heap merge** | 419–632 | **213** | **9.1%** | scratch 22.2→37.3 GB (+15 GB, child payload ~12.3 GB + bucket streams) at ~60–70 MB/s; RSS flat 4.0 GB; ext flat 38; no spool files. `flat_process_single_buckets` heap merge is single-threaded over N=2.45 B records/391 streams |
| **Depth-0 stage-1 route sweep: broad-shard 16× read** | 632–759 | **127** | **5.4%** | active child shard ~12.3 GB with `gid_lo=0,gid_hi≈391` read by all 16 route blocks (`flat_shard_next_in_range`); route write grows scratch 22.5→34.8 GB (~12.3 GB); 16×12.3 GB ≈196 GB page-cache reads |
| Depth-0 stage-1 phase A/B | 759–776 | 17 | 0.7% | route 12.3 GB exchanged for next active payload; scratch flat ~22.7; ext 33→32 |
| Remaining Normal/Eof layers (spool extents climb 111→6,110) | 776–2,148 | 1,372 | 58.5% | ~126 leaf-bearing layers; `flat_scan_desc_partitions` + route_sweep + phase A/B per layer; spools accumulate |
| **Deep-layer / residual tail** | 2,148–2,665 | **517** | **22.0%** | scratch flat ~19.77 GB, ext flat 6,110, RSS flat 4.07 GB, **no new spool files**; low-memory deep layers: repeated long-prefix groups surviving to depth 64 (serial single-parent/merge and/or repeated full passes), plus depth-64 residual comparator leaves. Must be split by per-layer instrumentation |
| Final spool merge (W13-C parallel) | 2,665–2,746 | 81 | 3.5% | matches `TOKEN_SPACE_EXPANSION_MERGE`: scan 21.09 + merge 19.69 + digest 39.70 = 80.73 s |
| **Total S3** | | **~2,352** | **100%** | logged 2,346 s |

Key consequence: **~340 s (14.5% of S3, 11.5% of total wall) is directly attributable to two structural defects in the root/first layer** (serial single-parent heap merge and 16× broad-shard read), and **517 s (22% of S3)** is a low-occupancy deep tail. The remaining 1,372 s is the steady layer band at ~8 cores. The serial root segment also explains the occupancy gap: 213 s at ~1–2 cores instead of 16 costs ~3,000 core-s.

100 GB pre-W13 monitor shows the same structure at scale: S3 expansion 31,143 s = 82% of wall; scratch ramps during root phase B for ~3.6 ks (t≈6.0–9.6 ks, well before spools start at t≈10.8 ks); steady spool-bearing band t≈10.8–32.5 ks; low-extent-change tail t≈32.5–36.8 ks ~4.3 ks (includes pre-W13 serial final merge and deep layers; W13-C parallel merge was not in that binary). W9's 13.69 TB FS writes at 100 GB vs 0.80 TB at 10 GB (13.66 TB in the W10 100 GB run): **IO amplification rose from ~80× input at 10 GB to ~137× input at 100 GB** (326 B/sym → 558 B/sym), so width/pass work grows superlinearly with N.

## Pass count, route width, IO amplification, descriptor scans, leaf handling

- **Layer count**: 128 Normal layers (2×64 depths) dominates; Eof layers are sparse. Spool counts with 16 blocks are 2,021 (10 GB), 2,023 (1 GB), 2,027 (100 MB); spools/blocks ≈126–127. W14A 100 MB spools scale exactly with workers (2,027 at 16; 4,035 at 32; 7,931 at 64; 15,268 at 128), confirming each layer creates one spool per block that emits leaves. The 10 GB tail plateau at ext 6,110 and the 100 GB ~6,095 spool extents show deep-layer tail is a first-order cost, not noise.
- **Route width**: `fixed=ceil((bucket_bits+gid_bits+17)/8)` + delta varint; at 10 GB early root = 5 B/record (4 B fixed + 1 B delta), depth-1 = ~6 B, deep layers ~8–10 B; at 100 GB/1 TB `gid_w` for child payload is 5 B (n>2^32) vs 4 B at 10 GB, and delta varints grow by ~1 B. Ledger uses 8 B/active record. At 1 TB: Q 4N = 980.46 GB, route 8N = 1,960.91 GB, spool 3.25N = 796.62 GB, samples 30.64 GB, perm 30.64 GB, docs 2.58 GB ⇒ 3,801.85 GB (`bounded.rs:315-360`; `resource-policy.md:63-77`). 100 GB ledger after W13: 380.94 GB; 10 GB ledger_s3 38.07 GB (full-build ledger peak is S2 42.00 GB).
- **IO amplification**: measured `/usr/bin/time` FS outputs: 10 GB = 1,562,496,520×512 = **800.0 GB written (80× input, 129× output)**; 1 GB = 65.4 GB (65×); 100 MB = 6.08 GB (61×); 100 GB W10 = 26,683,354,880×512 = **13.66 TB (137× input)**. FS inputs are only 10.46 GB at 10 GB / 1.83 TB at 100 GB because page cache absorbs rereads, but CPU/sys pay for page faults (118.9 M minor faults at 10 GB; 3.66 B at 100 GB), 54.7 M/1.26 B voluntary context switches, and ~2.7 ks/56 ks sys CPU. S4 alone accounts for ~17×(3N write + member write)+decode 17×3N ≈ 265 GB writes at 10 GB; S3 accounts for ~490 GB (~50× input). Route + active payload writes plus two route reads per active record-layer explain the rest.
- **Descriptor scans**: `flat_scan_desc_partitions` is a serial `for gid in 0..groups` walk every layer (`6644-6675`); total descriptors per layer = active groups (can be millions on mid layers; at 100 GB `PFP_LIFT shared_groups` and group counts scale with corpus). No log counter exists today; at 1 TB this is a serial O(groups×layers) scan and a likely hidden tail contributor. It is storage-order sequential (legal under `MACHINE_LAW`) but not parallel and not fused with route reading.
- **Leaf handling**: singleton leaves are cheap (perm atomic + sample + spool); Normal depth-64 residual leaves gather 65 Q symbols and comparator-sort, and comparator beyond 65 tokens falls back to random mutexed `ctx.q.get`; Eof/Emit leaves sort by repeatedly calling `ctx.succ(occ)` and `occ_of(p)` binary search; `perm` does n random atomic RMWs into n/8 bytes (30.6 GB at 1 TB, the exact MACHINE_LAW bitmap shape that costs 1.35 µs/touch at 4 GB); `flat_is_leaf` ignores `leaf_max` for Normal depth 64 and Emit; the 805 MB leaf workspace is charged once, not per concurrent worker; `sort_slice` can implicitly start a 256-thread rayon global pool despite `-j16`.
- **Derived queue/worker state**: `s3_resident_bytes` 1 TB = 177.28 GB at w16, dominated by `(m+1)*8 + m*8` (succ + occ_start ≈126.8 GB), `n/64*8` perm 30.64 GB, per-worker loaded partition workspace `w*min(n,32M)*32B` =16.38 GB, and fixed buffers; each extra worker adds ~1.024 GB partition_ws plus sort/merge ~0.023 GB; w32 ≈193 GB, w64 ≈226 GB, w128 ≈291 GB (before page-cache charging in the 512 GiB cgroup).

## Design candidates (one-path, bounded memory)

Ordered by expected leverage. All are unconditional generic SymbolTape/PFP/S3-LAYERFLAT changes; none introduces a scale/codec/env branch, a semantic shard, or an XSTK3 artifact change. Execution-only boundaries never enter `exec_range_dir` or the logical digest.

### D1 — Direct child-partition writing + parallel single-parent p-block direct write (remove serial heap merge and broad-shard 16× read)

Mechanism:
1. In phase B (and single-parent phase B), replace one monolithic child payload shard per block with `S` bounded **child dense-partition sub-shards** (for next layer's global gid partition geometry; e.g., `S ≤ 16`, writers buffered at chunk payload in the same per-block pay file as separate extents). Each sub-shard gets exact `gid_lo/gid_hi` and a p-ordered record stream; route sweep opens only sub-shards overlapping its dense block, so every active record is read once instead of once per overlapping block.
2. For huge single-parent groups (root and any `hi-lo==1 && count>single_parent_rec`), use the already-parallel p-block count plan (`FlatSinglePlan`) to map each bucket to its global dense child gid/base (`cbase`) without building per-bucket streams. Scatter p-blocks stream their p-ordered route records once, assign child gid, and append directly to the child partition sub-shards (p-block segments ordered by disjoint p ranges, with `prev_p_base` carries). No per-bucket `FlatBucketReader` heap and no serial merge over N.
3. Keep leaf buckets bounded: Normal non-depth-64 leaf buckets are singletons (`count≤1`), so at most `nbuckets` leaf entries per task (a few MB for 393; for one-stage radix below, singleton entries ≤100k, ~2.4 MB) can be emitted in base order after the p-block stream. Eof leaf buckets (≤256) keep the existing bounded leaf path or spill by bucket. Enforce `count≤leaf_max` per leaf or split/external-merge oversized Normal depth-64/Emit leaves.

Exactness invariants/carries:
- Bucket→child gid mapping must equal current `alloc_group` prefix order `(parent gid ascending, bucket ascending)`; child rank base `cbase = parent pbase + sum_{b'<b} count[b']` is unchanged.
- Sub-shard p-block segments: each segment is strictly ascending p; segments cover disjoint p-ranges in ascending order; `prev_p_base` initializes each segment delta; route sweep checks strict p across segments and exact `seen_total==layer.records`; leaf spool bases remain rank-ordered with existing hole/overlap checks.
- `flat_perm_set` uniqueness can be retained initially; if replaced, do it separately with exact structural/count proof + tests.

Expected impact (10 GB): root 213 s serial merge + layer-1 127 s 16× read are 340 s (11.5% wall) directly removed; plus whatever fraction of the 517 s deep tail is single-parent serial merges (likely large). Parallel p-block scatter/write over 16 lanes should cut root to ~15–30 s and layer-1 read to ~10–15 s; total expected **−300 to −500 s wall at 10 GB (10–17% total)**, CPU −1.5–3k s, and lower page-cache/fault pressure. Scratch: bucket streams disappear; sub-shard buffers bounded at `≤16×64–128 KiB/worker` (~1–2 MB); files can stay per-block pay files with multiple extents, so inode count barely changes. 1 TB: same serial/16× cost would be ~3.6 ks root + ~1.3 ks layer1 per 100 GB and ~10× at 1 TB; direct writing removes it with O(1) extra memory; no ledger growth.

Risk: medium; needs unit tests for single-parent p-block order, sub-shard overlap, exact leaf bases, workers=1 vs 4/8/16, and all pins.

### D2 — Direct child partitioning generalization / remove active-payload write+read (phase B emits next-layer route-ready records)

Once D1 gives bounded child partition streams, go further: in phase B, for each active child record compute `(child_gid, that child's next bucket)` using the same monotone `QCursor`/`OccCursor` and write a **next-layer route record** directly into the child sub-shards (child total groups `expected_groups[ki]` is known before phase B, so next `shift/parts` and low gid bits are known). The next layer's phase A/B read/merge these pre-bucketed p-block sub-streams (≤16 per partition, using `prev_p_base` carries) instead of reading an active payload shard then re-writing a route file. This removes the active payload write + payload read + route-sweep rewrite per active record-layer (roughly 1 W + 1 R + one full bucket-compute pass moved into phase B; net ~35–45% of per-layer IO).

Exactness/carries: route record must byte-match current `route_sweep` output for every record `(p, gid_low, bucket, prev_sym, delta)`; next bucket computed with identical `flat_route_bucket` semantics (`wl<=depth` Eof bucket, 9/8-bit or 17-bit digits, Eof succ bytes); p-block/sub-stream merge preserves global ascending p and strict checks; leaf bases unchanged. Requires updating `flat_route_block`/`FlatRouteReader` to merge pre-bucketed sub-streams and stage the route layout charge. Expected additional **−200–350 s wall at 10 GB**, CPU −2–3k s, scratch peak/live lower (no active-payload interchange); 1 TB route extent unchanged but write traffic drops substantially. Higher effort/risk; do after D1 is measured.

### D3 — Fused phase A/B via block-local dense gids + post-layer prefix/descriptor stitch

Change active child payload + descriptors to **block-local dense gids** (groups allocated 0..G_b-1 within each block, ordered exactly as current `(parent gid,bucket)` traversal). Leaf emission bases already come from parent rank descriptors (`pbase`), not child gid, so leaves can be emitted in this same single pass; active child payload records store local gid, with each block's `gid_base = prefix sum of earlier blocks' per-kind group counts` computed after all blocks finish (a tiny O(blocks×kinds) prefix pass). Descriptors are written extent-locally with absolute/block base and a small stitch fixes first gaps (or `FlatDescReader` treats extents with explicit `prev_end`/base). Next layer route sweep adds `gid_base` when decoding/filtering shards.

This eliminates the separate phase A review/count pass: one route read + one `flat_group_order` + one emit per layer instead of two route reads and two groupings; also removes the phase-A barrier (blocks can run independently), enabling dynamic work scheduling.

Exactness/carries: block-local order + global prefix must equal current global dense order; descriptor rank bases/gaps stitched exactly (`base_b - prev_end_a`); `FlatShard`/`FlatChildExtResult` carry `gid_base`; route/payload strict p and `seen_total==layer.records`; leaf rank bases/spool merge checks and permutation check unchanged. Tests: workers=1/2/3/16 exact outputs, forced tiny block fanout, mixed child kinds, empty buckets.

Expected: phase A is ~20–30% of steady layer work; combined with tail/residual, **−300–450 s wall at 10 GB**, CPU −3–5k s; scratch unchanged or lower; local gid may shrink child payload width at 100 GB/1 TB (5 B→4 B or less), reducing IO. Charge: same partition workspace; extra prefix table negligible. Risk medium-high; land after D1/D2 and per-phase Stage-0 instrumentation.

### D4 — Larger radix digits / fewer layers (single 17-bit Normal digit) + ledger-neutral pairing

Replace Normal's two stages (9-bit high + 8-bit low) with **one 17-bit symbol digit layer**: `Normal{depth,stage}` → `Normal{depth}`; `nbuckets = 1+sigma` (~100,280; bucket 0 Eof, 1..sigma symbol). This halves Normal layers 128→64, cutting route/payload passes, barriers, desc scans, and deep-tail layers roughly in half. One full-symbol digit is lexicographically identical to 9-bit then 8-bit, and dense child order/leaf rank bases/Eof semantics are unchanged.

Required code/ledger changes:
- `FlatRouteRec.bucket` must hold >65,535 and `flat_pack_fields`/route layout bucket_bits=17; keep `FlatRouteRec` at 24 B by packing `bucket` + leaf/child-slot tag into one `u32` (17 bucket bits + 2 flag bits) so `S3_FLAT_LOADED_BYTES` stays 32 B/record (else loaded workspace grows +25%).
- `flat_group_order`'s `bucket_offsets` becomes ~100k×u32=401 KB per worker (fine; charge/regression test). `flat_child_kind_candidates`/`child_kind_of` collapse to one Normal child kind (plus Eof).
- **Blocker**: current single-parent scatter uses one buffer per bucket (`FlatChunkWriter::open_shared(..., nbuckets, 64KiB)` → 100k×64 KiB =6.4 GB per worker) and `flat_process_single_buckets` a 100k-way heap. Must land D1 direct child-partition writing first; then buckets map to child gids directly and no per-bucket buffers/heap exist.
- Pair with `flat_spool` 17-bit packed symbols (17/8=2.125 B instead of 3 B: saves 0.875N = **214.5 GB ledger at 1 TB**, 21.47 GB at 100 GB, 2.15 GB at 10 GB; final BWT still expands to the existing 3 B format bit-identically) and remove the `perm` bitmap via exact structural verification (−0.125N = **30.64 GB** ledger/resident at 1 TB). Net 1 TB ledger change: route 8N→9N (+245.1 GB) − spool 214.5 GB − perm 30.64 GB = **0 GB ledger change**; required free stays ≈4.866 TB. Without the pairing, 1 TB required free rises to ≈5.136 TB (only ~0.10–0.14 TB headroom on current nvme2), so do not land one-stage alone.
- Exactness: verify one-stage vs current two-stage output equality on A3/100 MB/100 GB fixtures (same BWT order, leaves, samples, counts, SHA); route carries `prev_sym` unchanged; Eof/swap/window rules unchanged. Expected **−30–40% S3 wall (~700–900 s at 10 GB)** and similar CPU cut, on top of D1–D3; 1 TB resident −30.6 GB (perm), no route-width resident change. Risk high (wide-bucket single-parent memory, tests/guard) but highest algorithmic payoff after D1.

Alternative smaller variant: keep two stages for Normal but fuse **Eof byte stages** from `succ_bytes` to 2 stages of 16 bits (100 GB/10 GB: 4→2; 1 TB:5→3) with D1 direct writing; Eof layers are sparse, so lower priority.

### D5 — Execution-only p-chunk ranges / boundary carries (remove occupancy ceiling)

Extend the existing single-parent p-block idea (`FlatRoutePBlock`, `prev_p_base`) to all layers: divide `[0,N)` into `R` fixed execution-only position ranges (e.g., R=16–64) and store every active/route/child stream as per-range p-blocks inside shared extents. Work in a layer becomes `(dense partition blocks × p-ranges)` tasks (up to workers), not just `min(parts, workers)`. Because p-ranges are disjoint and ordered, each range's p-ordered records can be concatenated in range order without a global heap merge; boundary carries are exact: `prev_p_base` per stream/range, `OccCursor` initialized from `occ_start`/`block_occ` at range start (or carried), `prev_sym=Q[p-1]` per record (Q read-only), and delta decoding from `prev_p_base`. Rank bases/dense child gids remain global (computed from per-group counts, independent of execution ranges); leaf groups spanning ranges must either be sorted as exact partial runs and merged with the exact comparator, or constrained to `count≤leaf_max` and gathered whole per leaf. Boundaries never enter manifest/`exec_range_dir`/logical digest; all `first_p > prior_range_last_p`, count sums, strict p, rank-hole/overlap, permutation checks preserved.

Expected: raises S3 occupancy from ~8 to 24–48 cores (W118 achieved 94 cores with 256 lanes); once D1–D4 reduce CPU to ~10–12k s, 10 GB S3 wall could reach ~500–700 s; total 10 GB wall target ≤1.0–1.2 ks, 100 GB ≤10–14 ks, 1 TB with S1/S4 tuning ~1–2 days (subject to host/cgroup tests). Scratch: p-block metadata `O(streams×R)` only; streams stay in shared extents (no per-shard inodes); per-worker Q cursor rings add `w×R×S3_CACHE_BLOCK_BYTES` charge; route buffer charge unchanged if shared frame pool; no ledger increase. Risk high; requires careful leaf merge/carry tests and fresh 100 GB gate before 1 TB.

### D6 — Parallel layer scheduling / phase pipelining / work stealing

The layer graph is a forest: each `RunKind` has exactly one parent (`child_kind_of`); the Normal chain is strictly sequential by depth, but Eof branches split off at each depth and are independent. Proposal:
- Replace static `block_ranges` and per-layer `std::thread::scope` spawn with a persistent bounded worker pool and dynamic task queue (tasks = dense partition blocks/tasks; largest-task-first) to eliminate straggler barriers and spawning overhead.
- Overlap independent Eof branches with the Normal chain using the same bounded pool when Normal fanout drops below worker count (deep layers/tail); charge concurrent layers as sum of lanes (`w_total × partition_ws`) and cap concurrent layers (e.g., 2) so `s3_resident_bytes` remains an upper bound; each layer keeps its own route spool/leaf rank-disjoint ranges (spool merge orders by base, so safe).
- If D3 not yet landed, pipeline phase A summaries via ordered block prefix: block b's phase B needs only summaries of blocks 0..b; release a prefix ticket so block b starts while later blocks finish phase A; keep exact `gid_base`/`desc_prev_end` carry. Cap in-flight plans charged.

Expected: 5–15% wall reduction from stragglers/tail occupancy; mostly 10–20% in tail; low–medium risk. Charge updates required for any >1 concurrent layer full route buffer (537 MB at P=4096, 128 KiB frames) and per-lane workspaces; never exceed `w` total worker lanes.

### D7 — Worker fanout caps and dial decoupling

Evidence: W10 1 GB j16→j64 was wall-neutral (274.4→275.7 s) while CPU 1.80k→3.86k s, sys 284→1371 s, max RSS 4.04→10.26 GB, files 6116→24314; W14A current-binary 100 MB sweep: j32 wall −6.4% vs j16 but sys +82%, spools×2, S3 charge +13.1 GB; j64 wall +13%, sys +188%; j128 wall +71%, sys 8.6×, charge 106.7 GB. Extra blocks create duplicate spool/pay/desc extents per layer, more `FlatDescReader` opens, more page-cache thrash, and per-worker 1.024 GB partition_ws.

Proposal: decouple stage dials instead of one `-j`:
- S3 block fanout cap `min(workers, 16)` (test 24/32 only at ≤1 GB; at 1 TB, w32 raises S3 resident 177→193 GB and w64→226 GB before ~220 GB page cache, risking the 512 GiB cgroup). Keep 16 default.
- Spool merge blocks cap 16–32 (W13-C merge j32 −35% at 100 MB; total merge at 10 GB is only 81 s, so 16 is acceptable; don't scale merge states with j64).
- S1 lanes cap 16 initially (see D8); S4 threads cap 32 already.
- Record `TOKEN_BUILD_*` lane/worker logs and update `s3_resident_bytes`/ledger tests for any cap changes.
Expected: no wall regression; prevents 2–4× CPU/sys/file-count growth and protects 1 TB cgroup; small wall win if cap32 tested at1 GB. Risk low.

### D8 — S1/S4 tuning + IO batching (safe, independent)

- **S1**: 10 GB tokenize 316.9 s (10.8% wall) at 16 lanes; W131 single-core 3,575 s implies ~11.3 effective cores. 100 GB tokenize 4,184.6 s (11.0%) at lanes16, declared S1 credit 9.79 GB/16 GiB, in-flight budget 163 MB. At 1 TB S1 scales to ~31–35 ks (~9–10 h). Test lanes 16/24/32 at 1 GB/10 GB in the same run (decouple from S3 fanout); at 10 GB max_doc=8.39 MB, lanes32 needs ~3.8 GB of 16 GiB credit, so fits. Keep exact ordinal emission and `S1_RSS_CREDIT` plan; expected −50–100 s at10 GB (~2–3%), larger relative win at1 TB if lanes stay higher for typical max doc. Also try larger `window_docs`/lookahead only if lane starvation is observed (currently max buffered docs 89k of 131k window; plenty).
- **S4**: 10 GB wavelet+decode 136.1 s (4.6% wall) at 16 threads; 100 MB j16→j32 S4 2.62→1.75 s (-33%) in W14A. Decouple S4 to 32 threads (`S4_MAX_WORKERS=32`, S4 charge 282→563 MB; negligible) and re-measure 10 GB; expected −40–60 s (1.5–2%) at 10 GB, ~250 s at100 GB, ~1–2 ks at1 TB. Keep RANK_BLOCK-aligned stripes and carry digests exact.
- **IO batching**: raise `S3_FLAT_SHARD_BUF` from 8 KiB to 64–128 KiB (fix `s3_resident_bytes` shard charge to actual reader count; 64 KiB adds ~1 GB charged, or charge `w×spans×buf`); this cuts `FlatShardReader` `pread` calls 8–16× (W10 100 MB strace: 1,579,763 pread64 = 232 s of 370 s syscall time; `ensure_bytes` currently issues one 8 KiB pread per refill). Increase `S3_FLAT_CHUNK_PAYLOAD` 128→256 KiB if route buffer charge allows (halves pwrite/fallocate frames and tail-link pwrites; +0.5 GB resident). Batch route/bucket frame punches to ≥4 MiB where frames are contiguous or per-reader end; shard punch is already 4 MiB. Expected sys CPU −20–40%, wall −100–250 s at 10 GB; scratch unchanged. Risk low (byte contents unchanged; punch only consumed ranges; verify exact pins and strace counts at100 MB/1 GB).
- **Leaf fixes**: replace `occ_of` binary search in `flat_leaf_multi` with monotone `OccCursor` (positions are p-ascending per group); decorate Eof/Emit sort keys once (`(succ,p,slot)` with occs ascending → sequential `succ` reads) instead of O(k log k) `ctx.succ` calls in `sort_by_succ_p`; configure/disable the inner rayon pool (`sort_slice` currently can spawn 256 threads) to a bounded scoped pool ≤workers; enforce `leaf_max` for Normal depth-64/Emit (split or external merge) and charge `w×leaf_max×384` (or bound concurrency) in `s3_resident_bytes`; replace the global `perm` bitmap with exact structural verification (counts+order invariants per group/layer plus tests) or sequential chunked verification, removing 30.6 GB resident/ledger and ~2.45 B random atomic RMW at10 GB. Expected tail reduction 100–300 s at10 GB; removes the major 1 TB memory/refault risk.

### Expected combined impact (projections, not measurements)

Anchored to current 10 GB S3 2,346 s / total 2,946 s / CPU 23.1k:

| Stage | Key changes | 10 GB wall est. | S3 CPU est. | Scratch/1 TB ledger |
|---|---|---:|---:|---|
| Baseline W13-D | — | 2,946 s | ~17–18k S3 (23.1k total) | 38.07 GB S3 ledger; 3.802 TB 1 TB; resident 177.3 GB |
| Stage 1 | shard/chunk buffer + punch batching, leaf fixes, fanout/dial caps, S4=32 | ~2,650–2,750 s (−7–10%) | ~21k total | scratch same or slightly lower; S4 charge +0.28 GB |
| Stage 2 | D1 direct child sub-shards + single-parent direct write | ~2,150–2,400 s (−19–27%) | ~19–20k total | bucket streams gone; sub-shard buffers ≤~2 MB/worker; ledger same |
| Stage 3 | D3 fused A/B + D4 one-stage 17-bit + 17-bit spool + perm removal | ~1,300–1,700 s (−42–56%) | ~10–12k total | route 9N (+245 GB) offset by spool −214.5 GB and perm −30.6 GB ⇒ 1 TB ledger ≈3.802 TB unchanged; resident −30.6 GB |
| Stage 4 | D5 execution p-ranges/boundary carries + D6 scheduling/work stealing + S1 lanes tuning | target ≤1,000–1,200 s | ≤9–11k total | metadata O(streams×R); cap concurrent layers/worker lanes in charge |

100 GB projection after Stage2–3: S3 31,143 s pre-W13 × (CPU cut ~35–45%) / occupancy(~9→16–24 with Stage4) ⇒ ~8–15 ks total wall (2.3–4.2 h; Stage2–3 maybe 5–8 h; measure, do not claim). 1 TB: current linear S3 wall ≈260–310 ks (3–3.6 days) plus S1 ~9–10 h and S4; Stage2–3 should cut S3 CPU ~40–50% and remove serial root/tail hours; Stage4 plus S1 lanes32 aims at ≤1–2 days, but S1 remains ~100–200 ks CPU at 1 TB unless lanes scale, and cgroup page-cache/refault behavior must be re-measured before any claim.

## 1 TB memory/disk implications (summary)

- Current 1 TB reference: S3 ledger **3,801,851,229,466 B** (Q 980.5 + route 1,960.9 + spool 796.6 + samples 30.6 + perm 30.6 + docs 2.6 GB), output projection 621.8 GB, required free (110%) **4,866,049,941,834 B**; S3 resident **177,277,891,911 B** (~165.1 GiB) at w16; cgroup hard max 512 GiB includes page cache; 100 GB W10 run already reached 416.4 GB memory.peak and 1.555 TB logical scratch with 228.6 GB `scratch_unlinked_or_mapped` peak and 136 GB tree RSS.
- D1/D2/D3/D5 add only `O(workers/buffers/lanes)` resident: D1 sub-shard buffers ~1–2 MB/worker; D3 prefix tables O(blocks×kinds); D5 p-block metadata O(streams×R) plus per-worker Q cursor rings; no corpus-proportional new structure. D7 caps keep per-worker partition_ws at `w×1.024 GB`; at w16 resident stays ~177 GB; w32 ~193 GB; w64 ~226 GB; do not raise without headroom in the 512 GiB cgroup.
- D4 one-stage radix alone raises route ledger 8N→9N (+245.1 GB at 1 TB; required free → ~5.136 TB, too tight against ~5.24 TB nvme2 free). Pair it with 17-bit packed leaf spool (−214.5 GB; lossless for sigma=100280) and exact perm-bitmap removal (−30.6 GB ledger and resident), making net ledger change ~0 and cutting resident ~30.6 GB. If pairing does not land, do not promote one-stage.
- D8 leaf fixes eliminate/limit the 30.6 GB random-RMW perm bitmap and random `succ` lookups into 63 GB (`m*8`) at 1 TB, and close the leaf workspace bound gap (currently one 805 MB charge vs up to `w` concurrent blocks and unbounded Normal depth-64/Emit leaves). This is a prerequisite for 1 TB cgroup/refault safety.
- Scratch/IO at 1 TB: current measured amplification grew 80×→137× input from10→100 GB; at 1 TB that is multi-10-TB writes per day of wall, so D1–D4's elimination of redundant passes and widths matters as much for disk endurance/page-cache as for wall. Hole-punching must remain within the existing ledger semantics; every design must update `charge_stage_ledger`/`s3_resident_bytes` and the S0 `statvfs` projection tests, and pass a fresh statvfs check before any 1 TB run.

## Prioritized staged worker plan

**Stage 0 — measure before changing (read-only / temporary instrumented branch, no format change)**
- Add per-layer counters (temporary, removed before commit or logged at low volume): kind, groups, records, blocks, route bytes, desc_scan_ms, phaseA_ms, phaseB_ms, single_parent_ms, broad_shard_read_bytes, leaf_multi count/bytes, residual Q.get count, perm touches, per-block max/mean runtime.
- Run 100 MB and 1 GB (and one 10 GB only if authorized) with `strace -c -f` after W13-D; record Pread/pwrite/fallocate counts and sys time. Confirm 10 GB monitor segment attribution (root 213 s, layer1 127 s, tail 517 s) and split tail into deep serial single-parent vs residual leaf.
- Baselines/pins: A3 logical `48ae06cb…` (and legacy `69fb6de6…` if gate checks it), 100 MB logical `06529f02…`, 1 GB `19674e31…`, 10 GB `2238fa53…`, 100 GB `8d2860f4…`/container `a3a7bd79…`/logical pins, byte 100 MB SXI2 `ee8d83b1…`/91,598,584 B; workers 1/2/4/16 invariance; guard baseline `i=134, ii=148, iii=370, unregistered=0`.
- Gate: no product source change; report measured serial percentages and syscall reductions targets.

**Stage 1 — safe independent wins (separate workers, land independently)**
- S3 block fanout cap16 + dial decoupling; S1 lanes measurement/cap; S4 threads32 (charge update); spool merge cap32.
- `S3_FLAT_SHARD_BUF` 8→64/128 KiB + charge fix; chunk payload 256 KiB if charged; punch batching (shard already 4 MiB; route/bucket frames coalesced where contiguous).
- Leaf fixes: monotone OccCursor, precomputed succ keys, bounded rayon/scoped pool, leaf_max enforcement + per-worker charge; retain perm until equivalent exact test/proof is ready.
- Validate A3/100 MB/1 GB/10 GB pins + range invariance; target −7–10% wall, sys CPU −20–40%, no spill/memory increase; scratch alloc ≤baseline.

**Stage 2 — direct child partition writing (D1)**
- Sub-shard child payload output; single-parent direct p-block scatter/write (no bucket-stream heap); leaf singleton handling bounded; keep exact rank/delta checks.
- Target 10 GB wall ≤2,300–2,400 s (from2,946), CPU ≤20k, scratch alloc ≤baseline; 1 GB/100 MB exact. Gate before any 100 GB run.

**Stage 3 — fused phase A/B (D3) then one-stage radix (D4) with pairing**
- Land D3 first (local gids + prefix/descriptor stitch): exactness workers1/2/4/16; target additional −300–450 s at 10 GB.
- Land D4 with paired 17-bit spool packing and perm removal: verify 1 TB ledger ≈3.802 TB (difference ≤ round-trip rounding), resident −30.6 GB, `s3_resident_bytes`/`charge_stage_ledger` tests updated; A3/100 MB/1 GB/10 GB exact; target 10 GB wall ≤1,300–1,700 s, CPU ≤10–12k. Do not land one-stage without ledger pairing.
- Optional D2 direct next-layer route after D1/D3 if measurements show route/payload interchange still dominant.

**Stage 4 — execution-only p-chunk ranges + parallel layer scheduling (D5/D6)**
- Prototype in isolated worktree: extend p-block descriptors/boundary carries to all layers; dynamic task pool/work stealing; overlap independent Eof branches under a bounded total-lane charge.
- Target occupancy ≥24–32 cores at 10 GB, wall ≤1,000–1,200 s; verify worker/range-count invariance and leaf partial-run merge exactness. 100 GB gate only after fresh 512 GiB cgroup run with `memory.peak`, `workingset_refault_file`, `pgmajfault`, no max/oom events, statvfs 110% margin; 1 TB remains separately authorized.

## Residual risks / open questions

- The 10 GB tail 2,148–2,665 s (517 s) cause is inferred from flat scratch/RSS/ext counts; it must be split by Stage-0 per-layer instrumentation (deep unary layers vs oversize single-parent merges vs depth-64 residual comparator leaves).
- One-stage radix requires replacing u16 bucket and per-bucket single-parent buffers; without D1 it can OOM at 100k buckets. The 1 TB disk fit after one-stage is only safe with the spool+perm ledger pairing; verify actual `statvfs` free at run time.
- S1 at 1 TB may hit the 16 GiB lane credit/window bound as max doc size grows; decoupled lane testing must include large-doc cases and preserve exact ordinal refusals.
- D5 leaf groups spanning p-ranges need an exact partial-sort/carry merge or strict leaf_max confinement; do not assume leaf groups are contiguous in p.
- 512 GiB cgroup charges file-backed page cache/mapped scratch; any increase in Q/succ leaf random access risks refault wall not visible in anonymous RSS. Keep leaf/succ/perm fixes ahead of any 1 TB attempt.
- No 100 GB/1 TB run after W13-D; all post-W13 100 GB/1 TB wall/scratch numbers above are projections/scaled from measured 10 GB or pre-W13 100 GB evidence.

## Start Here

Open `xsa/src/symbol_expansion.rs:8876-9149` (`process_layer`), then `8167-8340` (`flat_process_single_buckets` serial heap merge), `6318-6470` (`flat_route_block` broad-shard filtering), `6112-6144` (`FlatShardReader` 8 KiB pread), and `6840-7013`/`4561-4795` (leaf residual/perm). Cross-check against the 10 GB monitor timeline in `/mnt/nvme2n1/erikg/w13d-ladder/10g/10g/build_record.json` and the stage counters in `/mnt/nvme2n1/erikg/w13d-ladder/10g/10g/logs/build/xstk3_rebuild_10g.stderr.log:45-50`. The highest-leverage first implementation is Stage 2/D1 (direct child partition writing + direct single-parent p-block write), because it directly removes the measured 213 s+127 s (~14.5% S3) serial/16×-read defects and is a prerequisite for one-stage radix.

```acceptance-report
{
  "criteriaSatisfied": [
    {
      "id": "criterion-1",
      "status": "satisfied",
      "evidence": "Read-only W14-E performance design written to /home/erikg/.pi/agent/sessions/--home-erikg-sxgc--/subagent-artifacts/outputs/edc6b4ef-5212-47cb-b9c3-f4564f55c154/task-5.md with measured 10GB/100GB stage attribution, monitor-inferred S3 wall decomposition, layer/route/pass/IO/descriptor/leaf analysis, occupancy explanation, concrete one-path designs with exactness/carries and 1TB mem/disk implications, and a prioritized staged worker plan; no code edits or heavy runs."
    }
  ],
  "changedFiles": [],
  "testsAddedOrUpdated": [],
  "commandsRun": [
    {
      "command": "read TAPE_VISION.md, MACHINE_LAW.md, docs/resource-policy.md, xsa/src/symbol_expansion.rs, xsa/src/bounded.rs, xsa/src/token_build.rs",
      "result": "passed",
      "summary": "Extracted current S3-LAYERFLAT layer geometry, pass structure, leaf/route code, resident and ledger formulas, and S1/S4 dial code"
    },
    {
      "command": "read W9/W10/W13 receipts, W13D 10GB/1GB/100MB logs and build_record monitor, xstk3-rebuild 100GB log/build_record, W10 perf summaries/strace",
      "result": "passed",
      "summary": "Extracted exact stage timings, CPU/sys/occupancy, scratch/FS IO, monitor transitions, and worker-dial measurements; no build or large run executed"
    }
  ],
  "validationOutput": [
    "10GB W13D wall 2945.79s: S3 expansion 2346.15s (79.65%), tokenize 316.91s (10.76%), S4 136.15s (4.62%), S2 18.47s, pack+validation 40.82s, residual 87.3s; CPU 23065s user20336+sys2729 = 7.83 avg cores",
    "10GB monitor segmentation: root route/prelude ~25s; root serial single-parent phase B 419-632s (213s, +15GB scratch); depth0 stage1 broad-shard route sweep 632-759s (127s, 16x read of ~12.3GB shard); layer1 phase AB 17s; steady layers 776-2148s (1372s); deep residual/serial tail 2148-2665s (517s, ext/RSS flat); parallel merge 2665-2746s (81s)",
    "10GB FS outputs 800.0GB (80x input, 129x output), 118.9M minor faults, 54.7M voluntary context switches; 100GB pre-W13 FS outputs 13.66TB (137x input); 100GB wall 37975s, S3 31143s (82%), avg cores 9.08",
    "Layer/spool evidence: 2021-2027 spools at 16 blocks (~127 leaf-bearing layers) at 10GB/1GB/100MB; spools scale 2027->4035->7931->15268 with workers 16->32->64->128 in preliminary W14A 100MB sweep",
    "1TB ledger 3.80185TB = Q4N 980.5GB + route8N 1960.9GB + spool3.25N 796.6GB + samples/perm/docs 63.9GB; resident 177.28GB at w16; one-stage route+9N offset by 17-bit spool -0.875N and perm -0.125N"
  ],
  "residualRisks": [
    "10GB 517s tail cause is inferred from flat scratch/RSS/extent monitor; Stage-0 per-layer instrumentation must split deep unary layers vs single-parent merges vs depth-64 residual comparator leaves",
    "D1-D5 wall/CPU projections are estimates anchored to measured 10GB/pre-W13 100GB numbers, not new measurements; no 100GB/1TB run after W13D",
    "One-stage 17-bit radix needs D1 direct child-partition writing (100k-bucket single-parent buffers would otherwise exceed memory) and spool-packing/perm ledger pairing to keep 1TB free requirement ~4.866TB",
    "Leaf workspace charge gap (single leaf_max*384 vs concurrent phase-B blocks; Normal depth64/Emit ignore leaf_max) and perm bitmap random RMW (30.6GB at1TB) are 1TB memory/refault risks",
    "D5 execution p-range splitting of leaf groups needs exact partial-sort/carry merge or explicit leaf_max confinement",
    "S1 at 1TB may hit 16GiB lane/window credit as max document grows; lane scaling must be measured before promising 1TB wall"
  ],
  "noStagedFiles": true,
  "diffSummary": "No repository files changed; only the authoritative read-only scout report artifact was written outside the repo.",
  "reviewFindings": [
    "no blockers for read-only scout; highest-leverage implementation is Stage 2 direct child-partition/single-parent direct write, followed by fused A/B and paired one-stage radix"
  ],
  "manualNotes": "Report path: /home/erikg/.pi/agent/sessions/--home-erikg-sxgc--/subagent-artifacts/outputs/edc6b4ef-5212-47cb-b9c3-f4564f55c154/task-5.md. Includes measured citations to xsa/src/symbol_expansion.rs/bounded.rs/token_build.rs, W13D 10GB/1GB/100MB logs and monitor, 100GB pre-W13 build_record, W9/W10 receipts, and a preliminary concurrent 100MB worker sweep (not a committed receipt)."
}
```
