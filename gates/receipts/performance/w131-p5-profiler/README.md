# W131-P5 — token-path stage profiler, baseline attribution, and prioritized bottleneck report

**Lane:** W131-P5 (read-only/no product source edits; parallel with the live W130
100GB gate; **no push/merge**). **Base main:** `40860372`.
**Harness:** `gates/token_path_stage_profiler.py` (reusable CLI + sampler),
`gates/token_path_w131_p5_receipt.py` (bounded matrix + accepted-receipt
attribution driver), `gates/token_path_stage_profiler_test.py` (unit tests).
**Receipt:** `gates/receipts/performance/w131-p5-profiler/` (`metrics.json`,
`checks.json`, `patterns/`, `logs/`, `findings.json`, `MANIFEST.sha256`).

No 100GB token build, container, raw tokenization, verifier or oracle run was
performed. The live gate root `/mnt/nvme2n1/erikg/xstk2-100gb-gate*` and live
PIDs were not touched/read. Scratch/output used only
`/mnt/nvme2n1/erikg/w131-p5-profiler` (never `/tmp`). Product source is
unchanged (`git diff HEAD -- xsa` empty; `checks.json`).

## 1. What was measured

- **Bounded product builds** (fresh `xsa token-build`, direct mode-2
  `--exec-range-ranks 0`, `builtin-tokenizer`, source unchanged since W126):
  A3 (2,209 docs / 835,804 symbols) at `-j 8` and `-j 1`; 100MB (16,556 docs /
  24,270,243 symbols) at `-j 16` and `-j 1`. Exact logical pins matched:
  A3 `69fb6de6…`, 100MB `39bf09c4…`.
- **Read-only query profiles**: our fresh 100MB container (`--op next-token`,
  `--op query --limit 50`) and the pre-existing accepted read-only W126 A10
  container `/mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2` (`--op next-token`,
  `--op query --limit 100`, logical `9b8e8748…`; unchanged stat before/after).
- **Accepted-receipt baseline reconstruction** (exact, read-only, hashes in
  `metrics.json:baseline_from_accepted_receipts.accepted_sources`): W126 A10
  current streaming engine build + A10 query logs/JSONL, W126 100MB build, W125
  A10 in-RAM-S3/S4/S5 build, W122 A10 pre-streaming build, W128 streaming
  verifier LF cache calibration.
- Per run the sampler records stage wall, user/system CPU, occupancy
  (CPU-seconds/wall), OS thread count (rayon pool, PFP helpers), tree RSS/PSS,
  corrected true scratch extents (W125 union of dir-walk, open fds incl.
  `(deleted)`, mapped extents incl. `(deleted)`), minor/major page faults,
  `rchar/wchar/read_bytes/write_bytes`, and `/usr/bin/time -v` totals.
  Sampled phase CPU/IO/faults are lower bounds when a short helper exits
  between polls; exact product stage counters are reported beside them.

## 2. Exact baseline stage attribution

Current engine source is identical to accepted W126 (`efcf31be`, the last
product-source commit before base `40860372`).

### 2.1 Accepted W126 A10 10GB direct mode-2 single build (current engine)

`wall_s = 6381.459 s`; `time -v` wall 6382.0 s, user 32,510.54 s, sys 3,607.83 s
(565% CPU avg), max RSS 18,474,972 kB, tree RSS peak 18,707,580 kB
(19.16 GB), corrected scratch true peak 28,307,848,586 B (dir-walk 25.76 GB,
unlinked/mapped extra 14.74 GB), output 6,230,545,696 B.

| Stage (W126 engine) | Wall s | Share | ns/symbol | Source / definition |
|---|---:|---:|---:|---|
| **S1 tokenization loop** (`tokenize_ms`) | **3,575.503** | **56.03%** | **1,455.8** | `TOKEN_BUILD_STATS tokenize_ms`; single-core (0.996 occupancy measured at 100MB) |
| S1 residual (raw pre/post SHA-256, tokenizer/docs-map open, S.pak sequence hash, Q.ids reverse write, `from_bounded` validation, output hash/journal) | 64.889 | 1.02% | 26.4 | `wall - tokenize - expansion_total - pack - validation` |
| **S2 PFP parse + lift** (tool clocks, lower bound) | **51.085** | **0.80%** | **20.8** | sum `PFP_ID_PARSE` section clocks (35.265 s) + `PFP_LIFT_TIME` totals (15.820 s) |
| S2→ P1 parse detail | 34.728 | 0.54% | 14.1 | gather 26.127, scan 4.321, radix 2.285, root 1.020, name 0.975; `tail_bytes 21,299,072,720`, `tied_occurrences 72,155,105`, major faults 177,793 |
| S2→ P2→P1 lift detail | 15.695 | 0.25% | 6.4 | `expand 13.569` **single-lane** (`expand_lanes=1`, 2 waves × 41,253,230 slots, extent 79,061,732), sort 0.910, route 0.320; `PFP_LIFT_BUCKETS buckets=76 placement=317,624,588 B` forces the single-writer branch |
| **S3 streaming MSD expansion + BWT/SA emit** (`expansion_ms`) | **1,117.064** | **17.50%** | **454.8** | product counter; folded order verification; 100MB prelude (occ+wcap+Q digest+warm) measured 0.22 s (2.6% of S3) |
| **S4 wavelet + inverse decode + LF walk** | **1,527.081** | **23.93%** | **621.8** | derived: `expansion_total (2695.230) - S3 (1117.064) - S2 (51.085)`; cross-checked by the 100MB sampled sub-stage split |
| **S5 streaming pack/publish** (`pack_ms`) | 13.585 | 0.21% | 5.5 | product counter; single-threaded ~0.95 occupancy |
| **S6 streaming open validation** (`index_validation_ms`) | 32.252 | 0.51% | 13.1 | product counter; single core (~0.98 occupancy measured at A10 query) |
| **Total** | **6,381.459** | 100% | 2,598.1 | sum of rows = wall exactly |

S4 sub-stage split (measured at 100MB, scaled to the accepted A10 S4 wall;
**projection**, not a fresh A10 build measurement):

| S4 sub-stage | 100MB measured wall / share (j16) | Occupancy | 100MB I/O | Projected A10 s |
|---|---:|---:|---|---:|
| `build_wavelet_streaming` (17 levels, 2 sequential passes/level) | 8.056 s / 53.5% | **0.99 core** | rchar 2,576 MB, wchar 1,223 MB (~106 B/sym read, 50 B/sym write) | **819** |
| `inverse_wavelet_decode_to_bwt` (17 levels, ping-pong) | 4.412 s / 29.3% | **1.00 core** | rchar 1,304 MB, wchar 1,286 MB (~54 B/sym each) | **461** |
| LF extent build (in-place 3B→5B) | 0.280 s / 1.9% | 0.93 core | rchar 217 MB, wchar 146 MB | 20 |
| `lf_walk_self_check` single-cycle walk (warm page cache) | 2.264 s / 15.0% | **0.99 core** | ~94 ns/step; minflt 537 | **227** |
| tail/retire | 0.04 s / 0.3% | — | — | ~7 |
| **S4 total** | **15.05 s** | — | — | **1,527** |

This corrects the W123/W127 wall model attribution: the model prices wavelet
`69 ns/sym`, verify `289 ns/sym`, LF walk `150 ns/sym`; measured 100MB is
wavelet ~332 ns/sym + inverse ~182 ns/sym (together 83% of S4), LF build
~12 ns/sym, LF walk ~93 ns/sym. Total S4 per-symbol (~622 ns) matches A10
(621.8 ns/sym), so the **total** is calibrated but the **sub-stage split is
not**: wavelet/inverse are the S4 hotspots, not LF walk (while LF walk remains
the 100GB page-cache risk).

### 2.2 Accepted W126 100MB and historical A10 builds

| Build | Wall s | S1 tokenize | S2 tool | S3 | S4 derived | pack | validate | CPU% | RSS / scratch |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| W126 100MB (accepted, `n=24,270,243`) | 61.762 | 36.780 (59.6%, 1,515 ns/sym) | 0.340 | 8.222 (13.3%, 339 ns/sym) | 14.704 (23.8%, 606 ns/sym) | 0.158 | 0.361 | 749% | 615 MB / — |
| W131-P5 100MB `-j16` (this lane, load 110→143) | 67.334 | 41.396 (61.5%, 1,706 ns/sym) | 0.276 | 8.641 (356 ns/sym) | 15.054 (620 ns/sym) | 0.158 | 0.366 | 783% | 766 MB / 279.8 MB |
| W131-P5 100MB `-j1` (this lane, load 140→143) | 83.285 | 45.269 (54.4%, 1,865 ns/sym) | 0.767 | 19.320 (796 ns/sym) | 16.017 (660 ns/sym) | 0.159 | 0.370 | 712% | 529 MB / 279.8 MB |
| W125 A10 (in-RAM S3/S4/S5; historical) | 5,022.295 | 3,462.622 | — | 281.230 (`expansion_ms`) | — | 26.883 | 37.622 | 301% | 70.19 GB / 16.30 GB |
| W122 A10 k0 (pre-streaming; historical) | 6,336.399 | 3,772.056 | — | 387.854 | — | 24.907 | 39.591 | 278% | 79.87 GB / 12.69 GB (old monitor) |

A3 (small bounded build, `n=835,804`): `-j8` wall 2.920 s vs `-j1` wall 3.001 s;
tokenize 1.352 s vs 1.267 s (both occupancy 1.00); S4 0.594 vs 0.576 s; S3
0.274 vs 0.335 s. A3 is fixed-overhead/noise dominated (load 110–154); use
100MB/A10 for per-symbol scaling.

### 2.3 Query path baseline

Accepted W126 A10 read-only container (`n=2,455,979,819`; logical `9b8e8748…`):

| Op | patterns | open validation | startup (incl. span open) | query time | re-tokenized docs / tokens | wall | CPU | max RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| next-token | 88 | 35.491 s | 35.492 s | 0.101 s | 0 / 0 | 36.36 s | 99% | 6,737,196 kB |
| count | 88 | 32.117 s | 32.118 s | 0.022 s | 0 / 0 | 32.70 s | 99% | 6,736,200 kB |
| branch | 88 | 33.625 s | 33.627 s | 0.099 s | 0 / 0 | 34.56 s | 99% | 6,737,196 kB |
| **query (direct mode-2)** | **86** | **36.307 s** | **45.966 s** | **1,244.924 s** | **15,148 docs / 709,087,736 tokens** | **1,291.84 s** | **99%** | **8,534,748 kB** |
| query (read-only Tier-1 sidecar) | 86 | 33.937 s | 45.231 s | 3.751 s | 0 / 0 | ~49.6 s | 99% | 7,255,324 kB |

Direct `--op query` facts (accepted W126):
- re-tokenization is **96.4%** of the invocation wall (1,244.924 / 1,291.84 s),
  single-core (99% CPU; user 1,170.41 s, sys 120.89 s), 48,142,726 minor page
  faults; throughput **569,583 tokens/s**, 12.17 docs/s; average 46,810
  tokens/doc re-tokenized.
- accepted query JSONL has **18,287 located rows but only 9,062 unique
  doc_ids**; the current single-entry doc cache
  (`token_view.rs:927/1087`) re-tokenized **15,148 doc events** → 6,086 extra
  events (≥40% of events) are avoidable by grouping/caching per doc (doc-length
  weighted saving not measured here; rows/unique-doc = 2.018).
- Direct span source open re-hashes the raw corpus (`10 GB` on A10): measured
  span-source-open residual 9.66 s (accepted); at 100GB the raw hash alone is
  ~66 s (W129 measured 100GB hash 66.1 s) on top of open validation (~384 s).

Bounded spot queries (this lane, read-only):
- A10 `next-token` (2 patterns): wall 41.516 s; open validation 40.025 s
  (single core 0.98 occupancy); query 0.0 s; RSS 6,738,948 kB; open validation
  reads ~2× the 6.23 GB container (member hash + wavelet parse) and reports
  rchar ~12.5 GB, minor faults ~1.8 M.
- A10 `query` (2 patterns, support 51+54): wall 70.283 s (load 122–140);
  open 41.991 s, span source open 11.253 s, query 16.029 s (90 docs /
  3,122,651 tokens; 79 unique docs; 194,813 tok/s); RSS 6,963,076 kB; query
  single-core (open phase 0.98 occupancy; whole invocation 83% CPU due to
  I/O/host load).
- 100MB fresh container: next-token wall 0.428 s (open 0.401 s); query
  `--limit 50` wall 1.929 s (open 0.401 s, span open 0.642 s, query 0.787 s,
  82 docs / 559,167 tokens → 710,577 tok/s; 71 unique docs; RSS 192 MB).

W128 bounded verifier LF calibration (read-only A10 container; 4 KiB pread
block cache, not product mmap): default 24 GiB credit → total 2,049.0 s, LF
traversal 846.9 s (344.8 ns/step, 2,398,418 misses); 8 GiB credit → total
2,677.3 s, LF traversal 1,325.4 s (539.7 ns/step, 239,964,566 misses);
delta 237.6 M misses / 478.5 s ⇒ **2.014 µs per cold 4 KiB miss** (accepted
W128 figure). Product LF walk (mmap, warmed page cache) measured ~94 ns/step
at 100MB; at 100GB the LF extent is 122.8 GB (~11.3% of 1 TB RAM). W127 risk
model: 1% step misses ⇒ ~147,359 s (exceeds 24 h); max miss fraction for cap
~0.33% (model) / ~0.18% (measured linear). This is a scratch/page-cache risk,
not a reason to drop the exact LF-walk check.

## 3. Bounded measurements: occupancy, RSS, scratch, faults, I/O

### 3.1 S1 tokenization is serial (`-j` has no effect)

100MB `-j16` vs `-j1` sampled `S1_tokenize` phase:
`39.68 s @ 1.00 cores` (our earlier probe) / `41.57 s @ 1.00` vs
`45.46 s @ 1.00`; accepted W126 100MB `36.78 s @ 1.00` core. A3 1.36 s vs
1.28 s both @1.00. `threads_avg = 2` includes `/usr/bin/time`; OS threads of
`xsa` = 1 during S1. S1 is ~56% of A10 wall and ~60% of 100MB wall; at 100GB
W127/W130-plan extrapolates to ~10 h (24.56 B symbols × 1,456 ns/sym ≈
35,758 s = 9.93 h). `read_raw_doc` + `BuiltinTokenizer::tokenize_bytes` +
`ProductTapeSink::push_doc` is one ordinal loop at `token_build.rs:995`.

Secondary S1 work (100MB j16): `S1_pre` 0.586 s (raw SHA-256 + tokenizer/map
open), `S1_tokenize` includes sequence hash/docs finish ~0.17 s above
`tokenize_ms`, `S1_finish` 0.373 s (write Q.ids 97.3 MB reverse +
`SymbolTape::from_bounded` validation), `S6_validate` 0.422 s, `S7` output
hash 0.235 s. At 100GB these linear/hash residual pieces total ≈ 0.65 ks
(~11 min; raw pre+post hashes ≈132 s, output hash ≈60 s, S1 finish ≈320 s,
validation ≈320 s), which becomes material once S1 tokenization is parallelized.

### 3.2 S3: rayon global pool ignores `-j` and burns CPU

100MB sampled S3 (`S3_prelude` = OccIndex+wcap+Q open+`q_reverse_digest`+
warm; `S3_expand_main` = MSD distribution + emit + folded order verification):

| run | S3 wall (product) | prelude / main wall | main CPU-s / occupancy | OS threads avg / max | tree RSS peak | scratch peak | main rchar / wchar |
|---|---:|---:|---:|---:|---:|---:|---|
| `-j16` | 8.641 s | 0.220 / 8.426 s | **466.50 s / 55.37 cores** | 258.0 / 258 | 766 MB | 241.1 MB | 133 / 112 MB |
| `-j1` | 19.320 s | 0.247 / 19.101 s | **529.18 s / 27.70 cores** | 258.0 / 258 | 319 MB | 239.7 MB | 133 / 112 MB |

Even with `-j1`, 258 OS threads exist and S3 burns ~529 CPU-seconds in 19.1 s
of wall (~27.7 core-equivalents) while processing one batch item at a time.
`-j16` burns ~467 CPU-s in 8.4 s (~55 cores) despite a batch limit of 16 run
items. Root cause in current source: `expand_streaming_impl` uses
`rayon::prelude::ParallelIterator` (`symbol_expansion.rs:3845`, and
`leaf.positions.par_iter()` at ~3785) with **no `ThreadPoolBuilder` anywhere in
`token_build`**, so rayon creates a 256-thread global pool on the 256-core host;
idle workers spin, and `-j` only sets PFP helper OMP workers / batch size. This
also means the S3 resident credit formula `w*(leaf_max*48 + ...)` is charged
with `w = workers`, while the pool spawns 256 threads — a cap-accounting
mismatch to fix alongside the pool bound. (Verified: `threads_max=258` in
`-j1`, `-j16`; occupancy measured from `/proc` CPU deltas.)

At A10 W126 the `-j16` build ran at 565% average CPU over 6,382 s (36,118 CPU-s
total): S1 ~3,600 CPU-s, S4 ~1,500 CPU-s (single core), S2 small, leaving
~30,000 CPU-s attributable to S3's 1,117 s wall (with the same rayon spin).

### 3.3 S4 is uniformly single-threaded (0.99–1.00 core)

100MB `-j16` and `-j1` both show `S4_wavelet` 0.99/1.00, `S4_inverse`
1.00/1.00, `S4_lf_build` 0.93/0.92, `S4_lf_walk` 0.99/1.00 cores; OS thread
count stays 258 (dormant rayon pool) but CPU is one core. Combined S4 wall is
identical within noise across `-j16`/`-j1` (15.05 vs 16.02 s) and matches the
accepted A10 share (23.9%). S4 is the second-largest stage at A10 (1,527 s,
24%) and projected ~4.24 h at 100GB before P2; its I/O is almost entirely
page-cache-backed sequential scratch (rchar 4.3 GB, wchar 2.7 GB at 100MB
=`~300 MB/s` per single thread), with only ~2.3 k minor faults in LF walk
because of the warm pass. Corrected scratch peak at 100MB is 279.8 MB
(dir-walk 241.1 MB + unlinked/mapped 72.8 MB) at the S4 wavelet ping-pong
transition; tree RSS 766 MB; max process RSS 764.5 MB.

### 3.4 S2 and S5

- S2 at 100MB `-j16`: sampled 0.336 s (4.23 cores avg, 18 threads max), tool
  clock 0.276 s; `-j1`: sampled 0.818 s, tool clock 0.767 s (P1 parse 0.432 s
  – gather 0.143 s; lift 0.319 s). At A10 (accepted) S2 is only 0.80% of wall;
  the notable sub-bottleneck is the single-lane `expand` of the P1 lift
  (13.569 s of 15.695 s lift; `PFP_LIFT_BUCKETS` path) and P1 gather
  (26.127 s, 21.30 GB tail volume, 177,793 major faults). Tail ceiling is
  24 GB; A10 is already at 89% of it.
- S5 pack: A10 13.585 s (0.21%, 5.5 ns/sym), 100MB 0.158 s (6.5 ns/sym),
  occupancy ~0.95; scratch after S5 drops to 61.3 MB at 100MB; S5 is not a
  bottleneck. S7 output SHA-256 re-reads the published container
  (`token_build.rs:1438`); at 100GB that is a full 62 GB re-read (~60 s) that
  could be accumulated while S5 writes `.partial`.

## 4. Ranked optimization opportunities (cost / benefit / exactness)

All 100GB figures are projections from accepted A10 stage counters × measured
100MB sub-stage shares, using W127 projected `N=24,559,852,098` and `24.54 B`
tokens. They are not 100GB measurements. 100GB linear total from these stages
is ≈63.8 ks (17.7 h), matching W127 linear projection 63,823.8 s.

| Rank | Opportunity (owner) | Current cost (A10 / 100GB proj.) | Expected benefit | Exactness constraints / risks |
|---:|---|---|---|---|
| **1** | **P1 — parallel S1 doc/chunk tokenization with ordered sink/digests** (`token_build.rs:995`) | 3,575.5 s (56.0%) / ~35.8 ks (~9.9 h) | 8 workers → ~4.5–4.7 ks (~9x S1; build ~17.7 h → ~9.1 h); 100MB bounded run S1 41.6 s → ~5–6 s | One global TERM/SEP tape, exact `token_id_stream_sha256` (17-bit) and `token_counts_sha256`, exact docs/token_starts order, same `BuiltinTokenizer::tokenize_bytes`; bounded per-lane credit (`workers*(tokenizer+max_doc_bytes+ids+spans)+reorder<=16 GiB`); no semantic shards; handle doc-size imbalance with bounded ordered chunks; tokenizer crate thread-safety/pinned 0.22.2; all input modes |
| **2** | **P2 — S4 wavelet build: fuse zero-count pass into previous pass + execution-only block-parallel pass2** (`symbol_expansion.rs:2099`) | 819 s proj. A10 / ~8.2 ks (~2.28 h) | Fuse ~half of 106 B/sym read + parallel pass2 → ~0.6–1.0 ks A10 (save ~0.5–0.7 ks = 8–11% A10 wall; ~1.5–2 h at 100GB) | Byte-identical wavelet member/rank blocks/padding/C-table/per-range carry digests; internal chunks execution-only (global base/carry only, excluded from logical digest, never query-read); chunk buffers charged to S4 16 GiB credit, S4 209.4 GB scratch ≤256 GB cap; keep exact wavelet reference test + A3/A10 pins |
| **3** | **P3 — cap/configure rayon pool to `-j` workers (remove 255-thread spin & credit mismatch)** (`symbol_expansion.rs:3785/3845`; no `ThreadPoolBuilder` in `token_build`) | S3 1,117 s (17.5%) / ~11.2 ks (~3.1 h); measured 100MB S3 467–529 CPU-s per 8–19 s wall with 258 threads, even at `-j1` | Removes idle-spin CPU/contention (at 100MB S3 CPU can drop from ~500 to ≤~130 CPU-s at 16 threads; A10 ~30k CPU-s S3 exposure), aligns pool size with charged `w` credit, reduces variance; wall win to be measured (not claimed) | Output/schedule invariant; use local pool (`ThreadPoolBuilder::new().num_threads(workers).build()`) or single global set once at CLI start (avoid test/global-pool double-init); keep leaf/split order and exact order verification; respect 1..=256 dial, cap by S3 credit; no cap relaxation |
| **4** | **P3 — S3 sequential prelude/emit: compute `q_reverse_digest` in S1; parallel/pipelined leaf emit + positional BWT/sample writes; deeper execution-only run splitting** (`symbol_expansion.rs:1880/3625`) | S3 main 8.43 s/8.64 s wall at 100MB; prelude 0.22–0.25 s (~2.6%); A10 S3 1,117 s / ~11.2 ks | Eliminate separate Q backward read/hash (digest = SHA-256 of S[0..N-1) read forward; 98 GB read at 100GB ~150–200 s) and overlap sequential emit/hash/sample writes with parallel leaf work; occupancy is currently 55 cores but bottlenecked by emit/frontier and spin | Exact BWT bytes/hash, SA samples, perm bitmap, strict-order check; `q_reverse_digest` value unchanged (verified identity Q[n-2..0]=S[0..n-2]); keep `SymbolTape`/global order; execution-only chunking must not change range directory/digest; bounded buffers within S3 32 GiB credit; S3 scratch 240.62 GB peak (0.94× cap, 15.38 GB headroom W127) |
| **5** | **P4 — query span resolution: group occurrences by doc + bounded multi-doc tokenized cache + parallel per-doc tokenization** (`token_view.rs:927/1087/1514`) | A10 86-pattern direct query 1,244.9 s (96.4% of 1,291.8 s wall); 15,148 doc events for 9,062 unique docs; 569.6 k tokens/s single-core | Doc grouping/cache removes ≥40% of re-tokenization events on accepted JSONL (15,148→9,062); 8 bounded workers could cut remaining re-tokenization ~4–8× (A10 query ~0.1–0.2 ks vs 1.29 ks; 100GB query projection ~12.5 ks single-core → ~1–2 ks); preserves single-core exactness | Preserve v1 schema/accounting/range invariance/spans/refusals and exact JSONL order/limit/truncation semantics (map after collecting the same occurrence set; reorder internally, emit canonically); cache must be bounded/charged ≤ query 64 GiB credit (no O(corpus) cache); same tokenizer/span validation per doc; no sidecar/shard/format change; record max RSS ≤ cap |
| **6** | **P2 — S4 inverse decode + LF build fusion and parallel block decode** (`symbol_expansion.rs:2476/2596`) | 461 s proj. A10 / ~4.6 ks (~1.28 h) inverse; LF build 20 s / 203 s | Fuse final inverse level into LF extent write (drop 3N decoded intermediate read/write + 3N LF conversion) and parallelize inverse levels by stored rank blocks → ~0.1–0.2 ks A10 (save ~0.3–0.4 ks = 5–6% A10 wall; ~1 h 100GB) | LF mapping bytes must be identical; same rank-block accounting checks, reverse-Q digest and cycle closure; preserve exact LF self-check (no verification drop); bounded buffers within S4 16 GiB credit and lower S4 scratch peak (209.4 GB → savings); keep accepted A3/A10 certificates |
| **7** | **P1/P4 — S1 finish & S6 open validation & post-hash serial tails: incremental sequence digest during S1; parallel block Q.ids reverse write; parallel streaming open validation; incremental output SHA-256 in S5** (`token_build.rs:1347/1438`, `xstk2.rs`) | A10 S1 residual 64.9 s + S6 32.3 s (1.5% combined) / ~0.97 ks 100GB; 100MB/A10 query open 36–40 s | Removes S.pak re-read for sequence hash and Q.ids serial reverse pass; overlaps member hashing/parsing in open validation (36–40 s A10 → ~10–15 s; 100GB ~384 s → ~100–150 s); incremental output hash saves a 62 GB re-read (~60 s 100GB) | Exact same SHA-256 digests/streams/refusal precedence/member SHA/padding checks; streaming open keeps one wavelet copy and RSS credit ≤64 GiB query credit; no extra whole-container buffer; S5 incremental hash equal to file hash; no mutation; A3/A10 query parity and refusal battery |
| **8** | **P2 — LF walk: keep exact single-cycle check, reduce surrounding cost/risk (warm/prefetch, fuse LF extent build; no mlock)** | 227 s proj. A10 / ~2.3 ks (~0.63 h) warm; W127 1% miss risk 147 ks | Warm sequential pass already yields 94 ns/step at 100MB; fusing LF build removes intermediate; prefetch/`posix_fadvise(WILLNEED)` may reduce 100GB eviction risk; no parallelization possible without changing certificate | Must preserve exact single-cycle/reverse-Q digest/closure certificate; do not drop verification; avoid mlock/unevictable 123 GB (memory-cap risk); LF extent charged in scratch ledger; keep 16 GiB S4 credit |
| **9** | **P3 — S2 P1-lift single-lane expand / P1 gather tail** (`lift.cpp:410-428` bucket writer; `parse.cpp` gather) | A10 S2 51.1 s total (0.80% wall): P1 lift expand 13.57 s single-lane; P1 gather 26.13 s; 100GB S2 ~0.5 ks + tail risk | Parallelize bucket expand with bounded per-lane output buffers/deterministic merge → save ~12 s A10 (~120 s 100GB); tail gather ceiling risk (A10 21.30 GB vs 24 GB ceiling) needs 100GB measurement | Exact inverse ranks/order/ties; bucket cursors/write buffers must be charged; scratch 24 GB tail ceiling unchanged; no cap relaxation; S2 32 GiB credit; low absolute wall benefit vs rank 1–4 |
| **10** | **P3/P4 — S5 pack** (`xstk2.rs:write_xstk2_file`) | A10 13.585 s (0.21%) / ~136 s | Tiny; only incremental output SHA-256 (already ranked 7); no whole-container change needed | Preserve deterministic streaming layout/member hashes/logical digest/atomic publish |

### 4.1 Architectural / parallel-range ideas (design-level, not product edits here)

- **Execution-only internal chunk ranges:** for S3 leaf distribution and S4
  wavelet/inverse level passes, partition the one global range into internal
  chunks sized to bounded buffers, compute per-chunk offsets with a
  prefix-scan, then write disjoint output extents at exact global offsets in
  parallel. These chunks are execution-only: they carry only global
  base/carry, never appear in `exec_range_dir`, never alter
  `logical_index_sha256`/logical members, are range-size invariant, and never
  change query answers. This is the clean way to get parallel occupancy without
  semantic shards or per-shard TERM/index/cap changes.
- **One-path convergence (design-only):** inline rank-ordered PFP events /
  lexical execution ranges for the token path (plan item 6) could eventually
  remove whole-corpus S3/S4 passes and converge with the byte range-native
  pipeline, but requires exact digest/order/range-invariance proofs and
  cap-accounted streaming execution; keep as a separate design lance, not a
  quick optimization.
- **Query path:** grouping by doc plus bounded LRU tokenized-doc cache and
  parallel per-doc tokenizer lanes is a query-side execution optimization only;
  no format/schema/shard change; the same direct-bound tokenizer and span
  validation remain authoritative.

## 5. Recommendations by lane

### P1 — Tokenizer/S1 concurrency
1. Implement bounded multi-lane doc/chunk tokenization in the S1 sink path
   (direct builtin mode first; keep all input modes streaming): per-lane
   `BuiltinTokenizer`, bounded doc buffer + ids/spans, ordered reorder window,
   single ordered writer that updates the 17-bit stream hasher, doc counts
   hasher, docs spool and packed S tape in exact ordinal order.
2. Keep `tokenize_bytes` unchanged; verify exact A3/A10/100MB logical pins,
   stream/count digests, SEP/TERM policy, docs/tokens tables, all refusal tests.
3. Charge per-lane state against S1 16 GiB credit and refuse fail-closed with
   numbers; cap workers to `-j` (and S1 credit); handle per-doc imbalance with
   bounded ordered chunks.
4. Secondary S1 wins: compute `sequence_sha256` incrementally during ordered
   push (drop S.pak re-read), compute `q_reverse_digest` from the same forward
   S pass (`Q[n-2..0] == S[0..n-2]`, removing S3 backward Q read), and write
   Q.ids reverse in bounded parallel positional blocks; keep exact hashes and
   validation.
5. Benchmark A3/100MB `-j1,4,8,16` stage counters and occupancy; require S1
   occupancy to scale with workers and no S1 credit overrun.

### P2 — S4 wavelet/LF optimization
1. First priority: `build_wavelet_streaming` — fuse pass1 zero-count/range
   histogram into the previous level's pass2 write, and parallelize pass2 by
   internal execution-only chunks with prefix offsets; byte-identical member
   and exact rank blocks/C-table/carry digests. Charge chunk buffers ≤ S4
   16 GiB credit; verify wavelet byte-identity reference test + A3/A10 pins.
2. Second: `inverse_wavelet_decode_to_bwt` — parallelize level blocks using
   stored rank blocks and fuse final level into LF extent construction
   (`LF = C[sym] + rank_before`); keep the streaming single-cycle LF-walk
   digest/closure verification intact; remove intermediate 3N decoded file
   reads/writes and reduce S4 scratch peak.
3. LF walk: keep exact single-cycle verification; keep sequential warm pass,
   consider `posix_fadvise(POSIX_FADV_WILLNEED)`/prefetch without mlock; do not
   target 100GB LF-page eviction with an unbounded cache. Re-measure A3/A10
   verifier certificates; update `bounded.rs` S4 wall-model constants to the
   measured split (wavelet ~332, inverse ~182, lf_build ~12, lf_walk ~93
   ns/sym) while keeping caps unchanged.
4. Do not alter the accepted A3/A10 verifier/LF certificates or drop exact
   self-check; no cap relaxation; benchmark 100MB and A10 single runs.

### P3 — S3/S2 expansion + PFP lift
1. Immediate: configure rayon to the `-j` worker count (local pool install or
   one-time global build before `expand_streaming`/`build_generic_global_index`)
   and verify `threads_max <= workers+O(1)`, S3 CPU drops, S3 credit formula
   matches actual worker memory; keep output byte-identical; test `-j1`/`-j16`.
2. S3: move `q_reverse_digest` to S1 forward pass; fuse/overlap sequential
   prelude scans; parallelize leaf BWT symbol gather and batch/positional BWT/
   sample writes while preserving exact rank order, BWT SHA, SA samples, perm
   bitmap and strict-order verification; consider deeper execution-only run
   splitting for leaf parallelism; charge buffers to S3 32 GiB credit and keep
   S3 ledger ≤256 GB cap (240.62 GB peak, 15.38 GB headroom per W127).
3. S2: parallelize the P1-lift `buckets` expand path with bounded per-lane
   buffers/deterministic merge (13.57 s → ~1–2 s at A10), and keep the P1
   gather/tail credit fail-closed; record that A10 tail 21.30 GB is 89% of the
   24 GB ceiling and re-measure actual 100GB tail before relying on S2 headroom.
4. Re-benchmark A3/100MB/A10 (bounded) and update the S2/S3 wall-model
   constants after the changes; no cap relaxation.

### P4 — Query/spans + streaming open
1. Direct `--op query` span resolution: collect the same occurrences, group by
   doc_id internally, tokenize each unique doc once with a bounded LRU
   tokenized-doc cache, and parallelize doc tokenization with bounded workers;
   emit JSONL/spans/accounting in canonical order. Accepted W126 A10 evidence:
   15,148 doc events vs 9,062 unique docs (≥40% event cut) and single-core
   569.6 k tokens/s; target several-fold query improvement with exact v1
   schema/refusals/spans.
2. Charge cache and worker doc buffers to the query 64 GiB credit; do not cache
   O(corpus) state; keep max RSS ≤ query cap and no mutation of raw/map/index.
3. Streaming open validation: parallelize member SHA-256/parse blocks in the
   existing streaming open (keeping refusal names/precedence and one wavelet
   copy; bounded buffers ≤64 GiB query credit) — A10 32–40 s open, ~384 s
   projected at 100GB; and overlap the direct span-source raw re-hash with open
   validation where exact identity checks permit.
4. Incremental output SHA-256 while S5 writes `.partial` (exact file hash,
   saves a 62 GB re-read at 100GB); keep atomic publish and validation order.
5. Benchmark read-only A10 container and bounded 100MB container; verify
   query JSONL/span parity/refusals and no-mutation.

## 6. Risks / exactness guardrails

- **Exact pins:** A3 `69fb6de6…`, A10 `9b8e8748…`, 100MB token `39bf09c4…`,
  byte SXI2 `ee8d83b1…` / `5aa10bac…`; one global TERM/SEP with
  `SEP == doc_count`; no semantic shards (`2^30`, `shard_dir`, per-shard TERM,
  `virtual_base`, query aggregation); range invariance and
  `logical_index_sha256` unchanged.
- **One-path law:** optimizations must remain in the generic `SymbolTape`
  pipeline; no codec chooser, scale threshold, hidden env gate or second
  product surface. Execution-only internal chunks must not become semantic
  ranges or enter the logical digest; `exec_range_dir` stays global base/carry
  metadata only.
- **Cap accounting:** caps remain XSTK2 ≤80 GB, scratch ledger ≤256 GB,
  per-stage credit ≤32 GiB (S1 16, S2 32, S3 32, S4 16, S5 8, query 64 GiB),
  tree RSS ≤256 GiB, wall ≤86,400 s, free ≥(scratch+output)×1.10. W127 S3
  scratch peak 240.62 GB (0.94×, 15.38 GB headroom), S4 209.40 GB; any added
  parallel buffers must be charged and fit headroom; keep fail-closed refusals
  with numbers; the live W130 operator 512 GB scratch amendment is gate-specific
  and does not relax design caps.
- **Rayon/cap mismatch:** current 256-thread global rayon pool exceeds the
  `w=workers` charge in `expand_streaming_impl`; capping the pool is both a
  performance and cap-accounting fix. Verify no new thread pool in other
  subcommands changes query RSS/threads.
- **S2 tail ceiling:** A10 P1 tail 21.30 GB vs 24 GB ceiling (89%); any 100GB
  growth refuses fail-closed `TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED`. Live
  W130 status is outside this lane; do not infer 100GB tail from this receipt.
- **LF page-cache risk:** 100GB LF extent 122.8 GB; warm walk projected ~2.3 ks
  at 94 ns/step, but 1% cold 4 KiB misses → ~147 ks. Keep sequential warm pass
  and exact LF certificate; no unbounded cache/mlock.
- **Tokenizer concurrency:** pinned `tokenizers 0.22.2` (onig) per-lane
  instances; exact 17-bit packed stream digest and counts digest require
  ordered stitching; bounded max-doc credit (100GB docs-map max doc 47.7 MB);
  no boundary inference from `0x1e`.
- **Query cache semantics:** grouping/caching must preserve the exact
  occurrence set/limit/truncation and canonical JSONL order, span validation
  and refusal codes; cache charged to query credit.
- **Host contention:** bounded runs ran at loadavg ~110–154; wall values are
  contention-sensitive (e.g., A10 query 52–70 s across repeats, 100MB j1
  74.9→83.3 s). Use per-symbol/stage-share comparisons and record loadavg;
  production 100GB still requires fresh gate.

## 7. Harness usage / reproduction

Reusable profiler:

```sh
# Bounded build profile (A3/100MB/1GB or any available corpus + docs map)
python3 gates/token_path_stage_profiler.py build \
  --xsa xsa/target/release/xsa \
  --raw RAW --docs-map MAP --out OUT.xstk2 --scratch /mnt/nvme2n1/erikg/w131-p5-.../scratch \
  --logs-dir LOGS --tag TAG --threads 16 --poll-s 0.05 \
  --expect-logical-sha <pin> --record-json REC.json

# Bounded read-only query profile (pre-existing container; never mutates it)
python3 gates/token_path_stage_profiler.py query \
  --xsa xsa/target/release/xsa --container C --patterns PAT.ids --op query \
  --work-dir /mnt/nvme2n1/erikg/w131-p5-... --logs-dir LOGS --tag TAG \
  --threads 8 --limit 50 --exact-budget 20000 --expect-logical-sha <pin> \
  --record-json REC.json
```

Full bounded matrix + accepted-receipt attribution (≈4.5 min on this shared
host; A3/100MB builds + read-only A10/100MB queries; no 100GB work):

```sh
python3 gates/token_path_w131_p5_receipt.py \
  --xsa xsa/target/release/xsa \
  --work-dir /mnt/nvme2n1/erikg/w131-p5-profiler \
  --out-dir gates/receipts/performance/w131-p5-profiler
python3 -m unittest -v gates/token_path_stage_profiler_test.py
```

Guards in the harness: refuses work paths under `/tmp` or the live 100GB gate
root and restricts scratch to `/mnt/nvme2n1/erikg/w131-p5-*` or nvme1; records
assets before/after (unchanged), container stat before/after (unchanged),
logical SHA pins, and product-source diff check.

## 8. Honest limits

- No 100GB build/container/raw tokenization/verifier/oracle run; all cluster
  numbers are reconstructed from accepted receipts (W122/W125/W126/W128) plus
  100MB/A3 spot measurements. A10 S2/S4 sub-splits are derived, not freshly
  measured at A10 (bounded A10 queries/open were measured read-only).
- Sampled per-phase CPU/IO/faults are lower bounds where short PFP helpers exit
  between polls; exact product counters and `/usr/bin/time -v` totals are
  included alongside.
- Thread occupancy includes dormant rayon pool threads; active occupancy is
  CPU-seconds/wall. The 258-thread rayon pool finding is measured on both
  `-j1` and `-j16` 100MB builds and is consistent with the accepted A10 565%
  CPU / 36,118 CPU-s profile.
- Shared-host loadavg 110–154 during bounded runs; A3 timing is dominated by
  fixed overhead and contention.
- Query JSONL unique-doc saving is a doc-event ratio; per-doc token-length
  weighted savings require the production P4 cache/grouping implementation.
- No serving/scale claim; no 100GB readiness claim; no cap relaxation;
  no push/merge.
