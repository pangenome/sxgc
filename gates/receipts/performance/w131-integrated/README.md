# W131-INT — integrated four-lane token-path optimization receipt

**Lane:** W131-INT. Base main `f9d1930d` (includes W131-P5 profiler + plan
docs; plan base `40860372`). Isolated worktree, one writer; **no push/merge**.
Parallel with the live W130 100 GB gate; `/mnt/nvme2n1/erikg/xstk2-100gb-gate*`
and live PIDs were never touched/read/written by any command; **no 100 GB token
build/container/raw tokenization/Tier2/G4/Pile/serving/scale claim**; scratch
only under `/mnt/nvme2n1/erikg/w131-int-*` (never `/tmp`). No filesystem-wide
`find /`; no product cap/credit/flag/env/fallback/codec-chooser change;
`docs/one-day-roadmap.md` untouched. Acceptance is not claimed here.

## 1. Integration

All four lane commits cherry-picked cleanly into this worktree (zero textual
conflicts; no conflict resolution was required):

| Lane | Original commit | Cherry-picked | Source files |
|---|---|---|---|
| P1 tokenizer/S1 | `2e8a68d0` (+receipt `d0ac9c63`) | `1ae3a2e3` (+`21c81154`) | `bounded.rs`, `token_build.rs`, `token_tokenizer.rs` |
| P2 S4 | `4cdf669f` | `e11d3efb` | `symbol_expansion.rs` (S4), `token_build.rs` (stats) |
| P3 S2/S3 | `f5848d82` | `70b0d8e4` | `symbol_expansion.rs` (S2/S3), `runtime/pfp/parse.cpp`, `lift.cpp`, `lift_buckets.hpp`, `tests/pfp_lift.py` |
| P4 query/open | `6c291541` | `5182d700` | `token_view.rs`, `symbol_expansion.rs` (validate_invariants) |

Semantic verification of the shared seams (all present in the merged tree and
exercised by the combined gates/tests):
- `symbol_expansion.rs` retains P2's parallel stripe wavelet build/inverse
  decode/LF self-check (`s4_wavelet_ms`/`s4_decode_ms`/`s4_lf_ms`, LF bucket LUT,
  popcount chunk validation, eager extent retirement), P3's bounded rayon pool
  (`workers` threads), parallel stable MSD distribution/emit, depth-local
  comparator, multi-segment runs, `s3_resident_bytes`, and P4's popcount
  `WaveletGlobal::validate_invariants` + `count_ones_range`.
- `token_build.rs` retains P1's bounded parallel S1 front-end
  (`plan_s1_parallel`/`tokenize_direct_parallel`, A3/A10/100MB exact stream
  hashes) and P2's `s4_*_ms` stats fields.
- `token_tokenizer.rs` retains P1's lane clone and 17-bit hasher block staging;
  `token_view.rs` retains P4's doc grouping, bounded LRU 32M-token span cache,
  parallel per-doc re-tokenization with `-j`, and exact span/refusal rules.
- One global TERM/SEP/no-shards path; fixed stage credits (`S1` 16 GiB, `S2`
  4 GiB tail / 24 GB spill, `S3` 32 GiB, `S4` 16 GiB, `S5`) unchanged; no env
  gate/hidden flag/fallback/codec chooser added (guard verified).
- Release binary sha256 `2f981f827a0c1ea636f2d98296f9ed7302c8e3117025c303ca93686e21847cc0`.

## 2. Combined exact validation (all pass)

| Check | Result |
|---|---|
| `cargo test --release --locked --offline --manifest-path xsa/Cargo.toml` | **182 passed / 5 failed / 2 ignored**; exact same 5 pre-existing W126 failures, 0 new; 19 new lane tests pass |
| `xsa/tests/pfp_lift.py` + `xsa/tests/pfp_parse.py` (freshly built from this tree, TMPDIR on nvme scratch) | **PASS** (parallel bucket/inverse exactness + refusals; lexical tape/parse suffix ranks/MSD naming) |
| A3 full exact gate (`gates/token_space_xstk2_w104.py`, wall 32.32 s) | mechanical PASS: logical `69fb6de6…` == pin; range invariance k0/k262144/k4096 logical digest + members identical; deterministic rebuild byte-identical; independent all-N direct-SA oracle exact; 38/38 frozen Tier-2 all policies; all four query ops exact; 35/35 refusals; 456 v1 schema/accounting records; no frozen-asset mutation; guard effective 0 |
| W128 streaming verifier on fresh A3 container | certificate exact vs accepted W128 receipt and W119 reference (0 content diffs); sequence `7424bb34…`; SA dump == W104 direct-SA oracle; Q dump == A3 tape |
| 100 MB token direct build (`-j 16`) | logical `39bf09c4…` == pin; out 62,395,272 B exact; wall **11.256 s** |
| 100 MB byte SXI2 pin (`-j 8`) | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` exact, 91,598,584 B; wall 21.81 s |
| 1 GB byte SXI2 pin (`-j 32`) | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` exact, 846,903,896 B; wall 96.20 s |
| **A10 10 GB single direct-mode2 build** (`gates/w119_build_run.py`, W122 caps) | rc 0, caps_ok true, no cap breach; logical `9b8e8748…` == pin; out **6,230,545,696 B** exact; wall **1184.738 s**; XSTK2 ≤ 8 GB (6.231 GB), corrected true scratch **25.47 GB** ≤ 32 GB, tree RSS **15.10 GiB** ≤ 128 GiB |
| W128 streaming verifier on produced A10 container (read-only accepted A10 Tier-1 stream/counts) | `ok=true`; logical `9b8e8748…`, sequence `cf8535ca…`, `sequence_matches_tier1_stream=true`, single-cycle LF steps 2,455,979,819; certificate **field-exact vs accepted W122, W126 and W128 certificates** (0 diffs each); accounted peak 25.62 GB ≤ 24 GiB credit; wall 2074.0 s, peak RSS 23.80 GiB |
| A10 direct query, 86 patterns (`-j 8`) | normalized JSONL equal to accepted W122 oracle, 86/86 records, 0 schema/accounting errors, occurrences equal; direct counters 0; docs/tokens `9138`/`171279935`; wall 83.37 s; open `span_source=direct_tokenizer`, logical pin |
| A10 sidecar query, 86 patterns | normalized equal to W122 and W128 accepted sidecar JSONLs; sidecar counters positive on all 67 located patterns (0/0 on the 19 zero-support patterns; sum 54,761 rank calls / 27,520 token reads); wall 27.90 s |
| A10 count / next-token / branch, 88 patterns | normalized equal to accepted W128 records; 0 schema/accounting errors; open validation **10610.3 ms** |
| Refusals | 26/26 accepted invalid fixtures byte-identical to baseline (rc/stdout/final stderr); 6 named refusals (`TOKEN_INDEX_SPAN_SOURCE_REQUIRED`, `TOKEN_INDEX_IDENTITY_MISMATCH`, `EXACT_BUDGET_EXCEEDED`, `TOKEN_INDEX_SHARDED_XSTK1_REFUSED`, `TOKEN_INDEX_FORMAT_REFUSED`, `TOKEN_INDEX_WAVELET_INVALID`) rc 1 with empty stdout |
| Guard | raw by_class `{i126, ii146, iii370, unregistered0}` unchanged; 370/370 exact W101 baseline matches; unmatched 0; new token/XSTK2 module class-iii 0; effective forbidden 0 under existing narrow W104 exception |
| No mutation | all 20 raw/map/Tier1/Tier2/A3/A10/100MB asset snapshots (size/mtime/inode + manifest hashes) unchanged; Tier-2 remains read-only `oracle_only` |

## 3. Combined speedups and stage timings

### 3.1 A10 10 GB single direct-mode2 build

All stage values are seconds from the product stderr counters / PFP tool clocks
(P5 stage model); wall is record wall. Shared-host loadavg during the build:
[112.89, 106.85, 105.04] → [88.19, 93.79, 100.06] (live W130 gate +
other users).

| Stage | W126 accepted | P1-only | **W131-INT** | INT vs W126 |
|---|---:|---:|---:|---:|
| S1 tokenize | 3,575.503 | 283.936 | **301.313** | **11.87×** |
| S2 PFP tool clock (lower bound) | 51.085 | 42.097 | **13.707** | 3.73× |
| — S2 parse sections / lift | 35.265 / 15.820 | 30.290 / 11.807 | **10.421 / 3.286** | — |
| S3 streaming MSD + BWT/SA emit | 1,117.064 | 1,169.790 | **345.269** | **3.24×** |
| S4 wavelet + inverse + LF | 1,527.081 | 1,592.425 | **425.611** derived (409.234 measured sub) | **3.59×** |
| — `s4_wavelet_ms` | ~819,000 (P5 projection) | single-thread | **39828.9 ms** | **20.6×** vs P5 |
| — `s4_decode_ms` | ~461,000 (P5 projection) | single-thread | **25666.9 ms** | **18.0×** vs P5 |
| — `s4_lf_ms` (build+populate+single-cycle walk) | ~247,000 (20k build + 227k walk) | single-thread | **343738.2 ms** | 0.72× (memory-latency bound) |
| S5 pack | 13.585 | 15.611 | **15.156** | 0.90× |
| S6 open validation | 32.252 | 37.453 | **10.519** | **3.07×** |
| S1/PFP residual | 64.889 | 69.326 | **72.880** | — |
| **Total wall** | **6,382.369** (P5 model 6,381.459) | **3,212.43** | **1184.738** | **5.39×** total, **2.71×** vs P1-only |

Resources: user+sys 7814.4+341.9 s
= 688% avg CPU (W126 565%; P1 1367%);
tree RSS peak 15.10 GiB (W126
18.71M KB, P1 19.82M KB); corrected true scratch peak
25,465,585,315 B (W126/P1 28,307,848,586 B);
output bytes 6,230,545,696 (same as W126/P1). The container sha256
`5559b481d436b5820b9a95abc437ac5809fdb4af1b05eec52d451bea24859abd` differs from W126/P1 because the manifest member
embeds the compiled-artifact identity (`implementation_sha256`); all logical
members 2/3/5/32/33/34 are byte-identical to P1's A10 container and the logical
digest is exact. Remaining A10 hotspots: S3 partition-key scans/sort, S4 single-cycle LF
walk, and S1 pinned-crate tokenization.

### 3.2 100 MB token direct build

| Stage | W126/P5 baseline | P1-only | **W131-INT** | INT vs W126 |
|---|---:|---:|---:|---:|
| wall | 61.762 | 27.953 | **11.256** | **5.49×** (vs P1 2.48×) |
| S1 tokenize | 36.780 | 3.532 | **3.663** | 10.0× |
| S2 PFP tool | 0.340 | 0.273 | **0.205** | 1.66× |
| S3 expansion | 8.222 | 8.010 | **1.969** | 4.18× (P1 4.07×) |
| S4 wavelet+LF (derived) | 14.704 | 14.470 | **3.889** | 3.78× |
| — wavelet / decode / LF ms | — | — | **812.5 / 489.1 / 2221.9** | — |
| S5 pack / S6 validate | 0.158 / 0.361 | 0.150 / 0.318 | **0.161 / 0.095** | — |
| peak RSS | ~615 MB | 2.33 GB | 2295.9 MB | lanes add bounded RSS |

(Loadavg 105.44→102.29; P2/P3 lane runs were at different shared-host loads;
lane receipts: P2 S4 7.4×, P3 S3 5.17× on 100 MB.)

### 3.3 A10 query/open (fresh integrated A10 container)

| Run | W122 accepted baseline | P4 optimized (accepted container) | **W131-INT** |
|---|---:|---:|---:|
| direct `--op query` 86 patterns `-j 8` | wall 1,272.69 s; query 1,224.08 s; 15,148 docs / 709,087,736 tokens; RSS 12.49 GB | wall 89.53 s; query 65.40 s; 9,138 docs / 171,279,935 tokens; RSS 14.01 GB; 450% CPU | **wall 83.37 s; query 62.19 s; 9138 docs / 171279935 tokens; RSS 13.24 GiB; 467% CPU** (wall **15.3×** vs W122; query **19.7×**) |
| open validation (`--op count`) | 46.82 s wall / 46,169.7 ms open | 11.37 s wall / 10,749.1 ms open | **wall 11.19 s / open 10610.3 ms** (open **4.4×** vs W122 baseline, 1.01× vs P4) |
| sidecar query 86 patterns | 56.76 s wall | 30.63 s wall | **wall 27.90 s; query 3.98 s** |
| count / next-token / branch 88 patterns | accepted W128 records | — | exact normalized match; wall 11.19 / 10.93 / 11.00 s |

Loadavg during query/open: see `post_a10_results.json` per command. Remaining
query hotspot is global rank/LF locate (`wavelet_rank_steps_sum
58846209` on the 86-pattern run), and
remaining direct-query wall is bound by the largest documents in the span cache
working set; `-j 1` remains serial.

## 4. Policies, limits, residual risks

- Exactness preserved: one global TERM/SEP/no-shards SymbolTape; range
  invariance (A3 all policies); v1 query schema/accounting; XSTK1/SXI2 and all
  corruption/identity refusals unchanged; byte SXI2 pins exact; guard
  effective 0; fixed credits/caps unchanged; no cap relaxation.
- A10 wall is a single shared-host run (loadavg 112.9
  → 88.2) while the live W130 gate and other tenants
  ran; stage ratios are algorithmic evidence, not a low-load calibration.
- `s4_lf_ms` (343.738 s) is still single-threaded and
  memory-latency bound; it is now the largest single S4 term and about
  29% of the A10 wall. S3
  partition key scans and S1 pinned-crate tokenization remain the next
  hotspots.
- No A10 credit-8G verifier run was repeated (default 24 GiB run only); no
  100 GB build/container/raw tokenization/Tier2/G4/Pile/serving/scale claim.
- `docs/token-path-perf-plan.md` carries the integrated status; no
  `docs/one-day-roadmap.md` edit.

## 5. Reproduce

```sh
CARGO_TARGET_DIR=<nvme>/w131-int-build/target cargo build --release --locked --offline --manifest-path xsa/Cargo.toml -j 32
CARGO_TARGET_DIR=<nvme>/w131-int-build/target cargo test --release --locked --offline --manifest-path xsa/Cargo.toml -j 32
python3 gates/token_space_xstk2_w104.py <xsa> --work-dir <nvme>/a3gate/work --out-dir <nvme>/a3gate/out
# W128 streaming verifier on the fresh A3 container: see logs/a3_verifier_comparison.json
python3 gates/w119_build_run.py --xsa <xsa> --out <nvme>/a10/out/a10.xstk2 \
  --scratch <nvme>/a10/scratch --logs-dir <logs> --record-json <record.json> --tag a10_build --poll-s 5 \
  -- --input-mode builtin-tokenizer --tokenizer <275m/tokenizer.json> \
     --tokenizer-config <275m/tokenizer_config.json> \
     --corpus /mnt/nvme2n1/erikg/pf-10gb.txt --docs-map /mnt/nvme2n1/erikg/emend/real/qa/pilemap10 \
     -o <nvme>/a10/out/a10.xstk2 -T <nvme>/a10/scratch -j 16 --exec-range-ranks 0
# W128 verifier on produced A10 (/usr/bin/time -v), see commands.json
# queries/refusals/guard/no-mutation: see commands.json and post_a10_results.json
```

**Explicit non-authorization:** no 100 GB build/container/raw tokenization, no
100 GB Tier-2/G4, no G4/Pile/serving/scale claim, no push/merge; independent
acceptance review required.
