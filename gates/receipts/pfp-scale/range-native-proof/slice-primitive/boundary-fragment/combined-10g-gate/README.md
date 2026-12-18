# W23: complete full 10 GB combined gate on merged main b6e35949 (W8-W21)

Base: `main` `b6e3594962b5bd892e44b3fb1e2809398d5eea9d` ("merge: gated
one-expansion primary grid for oversized/two-pass ranges (W20)"; W21 is merged
at `e68a4842`; W22 was not in base and its receipt is a docs-only note). Isolated
worktree only; no production code, no push/merge, no Emender/Tier-2 or
Architecture-B edits. Receipt commit only.

The lane closed the W20 gap: the **full** 10 GB product run with every merged
private compile/runtime gate active completed with `rc=0` and the exact canonical
pin, external `cmp_rc=0`, 64/64 contexts `text_at_calls=0`, one Route build, no
spool/temp leftovers, one row expansion, journal v4/chi-only/tail-v2 and
byte-reconciled compressed chi chunks. A fresh **100 GB plan-only** paged +
lookahead arm was also run (section 6).

## 1. Gates and identity

Gated binary: fresh `/tmp/w23-target-gated` build with all four private compile
gates:

```
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
```

(Run time env: `ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64
PFP_PAGED_ROUTE_DIRECTORY=1`.) W21's paged directory gate is compiled in and
exercised at runtime; the base contains W21 (`e68a4842`). A separate default
build (`/tmp/w23-target-default`, no compile gates) was used for identity and
compile-gate-ignore checks.

Both builds are clean `git=b6e3594962b5bd892e44b3fb1e2809398d5eea9d` with
`source_sha256=cbf3948fc07b6843b61c1ee3cdc8ef81643465c7bfb1739536ac9d8d142b01c7`
and 12 stage hashes. `xsa version --json` and direct recomputation of every entry
in the installed `MANIFEST.sha256` (`identity/bundle-verify-*.txt`):

| build | bundle (SHA256 of MANIFEST) | xsa binary SHA256 | git dirty | files checked / mismatches | selected stage hashes |
|---|---|---|---:|---:|---|
| gated 4-flag | `36b0a8a7bd5f17d20550d46a509016032d971e903553b518420a9d0d375765eb` | `c5ae8c1500c097277861ce6cb17c89becdd5218046d2f05f59146947c015f532` | false | 50 / 0 | range_fragment `2c380412...`, range_native `f034dc79...`, pfp_rows `209c1c05...`, xsa_finish `488b81bb...` |
| default | `16b94a8e73ddbfca1fcaebee9db230991bebb1f9c9a30d3103081bc5cf276ef0` | `ae29676fb40ae11483591b7ae523b959273618fc77780daa4335406400287f4d` | false | 50 / 0 | range_fragment `f876dd45...`, range_native `ffff561d...`, pfp_rows `24015129...`, xsa_finish `7a499f79...` |

`XSA_IDENTITY` is not emitted by the internal `--range-native-internal` dispatch
(pre-existing, same as W17/M1). Provenance was verified from `xsa version
--json`, full bundle-manifest hashing, and a default no-flag 100 MB launch with
the same default binary that wrote `XSA_IDENTITY version=0.1.0
git=b6e35949... source_sha256=cbf3948f... bundle=16b94a8e...` into
`smoke/default100m/xsa-identity-launch.txt` (work/checkpoint.journal).

### 100 MB combined smokes (preflight before the 10 GB run)

Both 100 MB smokes used the gated 4-flag binary and all six runtime envs, fresh
works, exact pin `ee8d83b1...` / 91,598,584 B:

- `smoke/rf100m-combined` (groups 16, workers/lanes 16, target 1,000,000,
  grant/cap 1 GiB): retained path, 16/16 grid primary, 16/16 contexts
  `text_at_calls=0`, `PFP_ROUTE_DIRECTORY phase=final bands=146 pages=3
  plan_builds=1 plan_adopts=16`, compressed chunks 16/16, rc=0, 40.61 s.
- `smoke/rf100m-combined-g4` (groups 4, same): forced oversize 0 retained / 4
  nonretained, scan `expand_rows=0`, run `expand_rows=100000503`,
  `ONE_EXPANSION_GRID checked=4 primary_wires=4 fallback=0`, compressed chunk
  merge 4/4, `PFP_ROUTE_DIRECTORY phase=final plan_builds=1 plan_adopts=8`,
  rc=0, 77.71 s.
- `smoke/default100m` (default no-flag `xsa build` with all six runtime envs
  set): exact pin `ee8d83b1...`, 91,598,584 B; zero gated runtime lines
  (`ONE_EXPANSION|PFP_ROUTE_DIRECTORY|RANGE_NATIVE_SHARED_PLAN|PFP_ROUTE_LOOKAHEAD`
  count 0), proving the compile gates are required and default output is
  unchanged.

`chi_witness_chunks_test` was compiled from current main with
`-DPFP_COMPRESSED_CHI_CHUNKS` and `selftest` passed:
`CHI_CHUNKS_SELFTEST_PASS roundtrips=108 ... refusals=22 ...`
(`chi-unit-selftest.stdout.log`).

## 2. Full 10 GB combined gate

Command: `arm-10g/command.sh`; work `/mnt/nvme1n1/erikg/w23/10g-combined/work`;
inputs exact W17/W20 geometry: raw `/mnt/nvme2n1/erikg/pf-10gb.txt`
(10,000,000,000 B, SHA-256 `178f411b...`), map `/mnt/nvme2n1/erikg/pilemap100`
(`seps.bin` 66,494,092 B, `daab7cf7...`), columns
`/mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`
(parse.u64 2,545,315,904; inverse 2,545,315,904; phrases.ref 5,627,345,352;
vocab 12,880,853,680; histogram 2,048); geometry `groups64 workers32 lanes32
target50000000 grant/cap4294967296`. Pinned `taskset -c 0-63`, GNU time, wall
2026-12-17T21:38:04Z → 22:23:12Z.

### Exact result

- `rc=0`; `RANGE_FRAG_DONE index=... bytes=7780454408
  sha256=5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`.
- **External `cmp_rc=0`** against `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/
  onemode-gates-131037/g10/i.sxi2` (7,780,454,408 B, `5f133df3...`).
- Plan `d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`
  (5,926 B, identical to W17 arm1/2, W20 partial and M1); trailer
  `7039b9f57c24cc47d99f0b134b9be24763fec633adc8e20d8df3f1a080fcb4b7`
  (368,694,320 B, identical to W17).
- GNU time: **43:30.27 (2,610.27 s)** wall, user 55,111.47 s + sys 1,297.80 s
  = 56,409.27 CPU-s (**21.61 avg cores**, 2161% CPU), **max RSS 101,340,980 KiB
  (96.65 GiB)**, 196,994,856 FS output blocks (512 B) / 15,684,120 FS input
  blocks.

### Contract checks

- Exactly **one** `RANGE_FRAG_ROUTE_BUILD builds=1` line
  (`wall_s=200.909473 cpu_s=3152.330164 maxrss_kib=22382200`) and one
  `PFP_PAYLOAD` (12,534,629,464 B unlinked posting extent, `posting_ram=0`).
- 64/64 `full/range.<g>/context.stderr` have one `SIDEBAND_TIME` and
  `text_at_calls=0`; zero non-zero `text_at_calls` (`arm-10g/contexts.txt`).
- Zero files matching `rows.*`, `sideband.*`, `*.transport`, `*.runs`,
  `*.chi-*`, `*.merge-tmp`, `*.tmp`, `*.temp`, `*.tmp-range-fragment`,
  `.route-dir-*` (`arm-10g/spool-files.txt`, count 0); empty `state/`; no
  `group` artifact under `full/range.*`.
- Journal `format=xsa-range-fragment-v4`, `state=complete`, `ranges=64`,
  `writer_mode=chi-only`, `tail_contract=xsa-range-tail-v2`, group log 64/64
  records g=0..63 all `writer_mode=chi-only` (`arm-10g/journal.json`,
  `groups.ndjson`).
- **One row expansion**:
  - `RANGE_FRAG_WIRES ranges=64 runs=3474883891 fresh=61 open=2 wires_s=1044.070968
    order_calls=297 order_desc=9129290112 expand_rows=0 order_s=11852.483295
    expand_s=0.000000`; `RANGE_FRAG_WIRES_PHASES oversize_scan_s=851.121884`.
  - `RANGE_FRAG_RETAIN ranges=64 lanes=32 batches=1 oversize_batches=1
    slot_cap=81844151 total_slot_capacity=2619012832 retained_ranges=0
    nonretained_ranges=64 replayed=0 replay_rows=0 replay_expand_s=0`.
  - All 64 `RANGE_FRAG_SCAN` lines `retained=0` and `load` 110,194,573..186,158,460
    `> slot_cap=81844151` (the exact W17/M5 oversized-range defect this lane's
    W20 prototype closes).
  - `RANGE_FRAG_RUN ranges=64 lanes=32 rows=10000000000 order_calls=297
    order_desc=9129290112 expand_rows=10000000000 order_s=13191.835326
    expand_s=16080.526417 wall_s=1140.418363`; scan 0 + run 10,000,000,000 =
    `row_expansions=1`.
  - `ONE_EXPANSION_GRID enabled=1 ranges=64 checked=64 fallback=0
    primary_wires=64 exact_jobs=0 exact_desc=0 exact_mass=0 rows=10000000001
    local_runs=3474883893 closed_runs=3474883891 ownership=1
    m11_samples_seed=54295061 position_reads=0 cache_verify_mismatches=0
    run_seam_calls=7385616097 run_position_reads=3552785473
    run_lce_calls=1195460934 run_prev_lcp_calls=733488169
    homog_tie_endpoint_successor_probes=825553394
    homog_tie_second_tail_probes=15093436 run_seam_slot_cached=7385615800
    sweep_witness_raises=3552785232 grid_cpu_s=9200.178015 cert_ops=275219929
    cert_bytes=636328980 cert_cpu_s=187.807411`.
    `closed_runs=3474883891` equals `RANGE_FRAG_WIRES runs`; stride-64
    `(3474883891-1)//64+1 = 54295061` equals the m11 seed exactly; no
    `ONE_EXPANSION_GRID_FALLBACK`/`_UNSUPPORTED` lines.
  - `ONE_EXPANSION_GRID_CERT ops=275219929 after_head=234472723
    bytes=636328980 cpu_s=187.807411` (2*(m+2) bounded metadata, matches W20
    partial ops/after_head/bytes exactly).
- **Compressed chi chunks and canonical reconciliation**:
  - 64/64 `ONE_EXPANSION_WRITER` (`state_ok=1 carry_ok=1`) and 64/64
    `ONE_EXPANSION_CHUNK_MERGE`, per-range fields reconcile and
    `chi_bytes == full/range.g/chi` size; sums `ordinary=2676917462
    deferred=7542 finish=2 total=2676925006`; 64/64 `XSA_FINISH_CHI_CHUNKS`
    writer lines (phase 1) sum chunks 40,877, bytes 3,230,865,035.
  - Chunk artifacts: **40,877 chunks**, chunk bytes **3,230,872,590** vs raw
    u64 bytes **21,415,400,048** (saved **18,184,527,458**, ratio **6.628**);
    per-range chunk headers raw==unique sum 2,676,925,006.
  - `XSA_CHI_CHUNKS_LAYOUT fragments=64 raw=2676925006
    fragment_unique_sum=2676925006 chunks=40877 chunk_bytes=3230872590
    raw_bytes=21415400048 saved_bytes=18184527458`;
    `XSA_CHI_CHUNK_MERGE fragments=64 chunks=40877 ranges=64 windows=4096
    max_active=64 max_block_bytes=8192 cursor_buffer_credit_bytes=67108864
    budget_bytes=4026531840 reader_fds=64`;
    `XSA_CHI_UNION_SORTED raw=2676925006 distinct=2676925006 duplicates=0
    ranges=64 external=1`; `BOUNDARY_FULL_M5 raw=2676925006
    chi=2676925006 overlaps=0 bytes=1294231276 union=external_sorted`
    (identical to W17 raw totals).
  - `chi_witness_chunks_test verify` against the **W17 default raw chi** per
    range: **64/64 `exact=1`**, raw_count equal to the chunk header/merge raw
    count (`arm-10g/chunk-verify.txt`); `convert` from W17 raw chi: **64/64
    canonical byte-identical** to the produced chunk files
    (`arm-10g/chunk-convert.txt`).
- **W21 paged Route directory + shared plan**:
  - `PFP_ROUTE_DIRECTORY phase=publish version=1 magic=XRPAGED1 bands=297
    team=32 page_bands=64 pages=5 page_bytes=167936 file_bytes=843776
    flat_band_bytes=14256 flat_layout_bytes=760320 flat_metadata_bytes=774576
    cache_pages=8 credit_bytes=1343488 plan_cache_jobs=4096 fd_used=1
    fd_peak=2 digest=c4a407c9cf2621bc lexical_order=1 publish_s=0.002677
    released_bytes=774576`.
  - `PFP_ROUTE_DIRECTORY phase=final ... bands=297 pages=5 ... lookups=4644
    page_hits=4639 page_loads=5 evictions=0 page_read_bytes=839680
    max_cached_pages=5 pinned_peak_bytes=839680 verify_pages=0 fd_used=1
    fd_peak=2 plan_builds=1 plan_adopts=64 plan_jobs=297
    plan_resident_bytes=0 plan_from_bands=1 digest=c4a407c9cf2621bc`;
    `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=297
    resident_bytes=0 publishes=1`. One plan build and 64 lane adopts (32 lanes
    × scan+run emits); no per-lane re-plan.
- **Lookahead/parallel** identical to W17 arm 2:
  `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128 generations=3 bin_cap=513
  parents=39 passes=39 stops=4 open_windows=0 gen_fallbacks=0
  digit_fallbacks=35 extra_decodes=4 max_children=44 look_bytes=460288`;
  `PFP_ROUTE_PARALLEL mode=lookahead team=32 pool=32 credit_budget_min=4293563024
  credit_configured=4293675192 credit_peak=11913216 waves=2 max_wave=38
  window=8 windows=6 max_window=8 extent_reserve_peak=1022310792
  extent_credit=0 splits=39 jobs=1248 log_events=0 fallback=0`; no
  `PFP_ROUTE_PARALLEL_FALLBACK`/`PFP_ROUTE_REFINE_REFUSED`.

## 3. Phases, wall/CPU/RSS and work disk

| quantity (seconds unless noted) | W23 combined (4 gates + paged) |
|---|---:|
| `PFP_VIEW_PHASES` total (census / scatter / plcp / rmq) | 41.713 (6.131 / 11.133 / 23.998 / 0.348) |
| `PFP_VIEW_SCRATCH` peak bytes | 7,437,094,933 |
| `RANGE_FRAG_ROUTE_BUILD` builds=1 wall / CPU / maxrss KiB | 200.909 / 3,152.330 / 22,382,200 |
| `RANGE_FRAG_ROUTE_PHASES` view_s / route_s / route_wall_s | 42.225 / 158.683 / 200.909 |
| `PFP_RADIX_PHASES` root_census / root_encode / refine / refine_decode / refine_encode | 6.044 / 36.154 / 115.998 / 50.338 / 65.634 |
| refine parents / steps / splits / refined_offsets / root_offsets | 39 / 184 / 39 / 3,442,399,914 / 9,129,290,112 |
| `PFP_RADIX` w / buckets / max_bucket / depth_passes / ranges / final_bands / root_buckets | 25 / 36,221 / 49,725,387 / 24 / 297 / 297 / 31,355 |
| posting extent = peak / census_bytes / posting_read_bytes / write_bytes | 12,534,629,464 / 28,441,514,015 / 4,570,765,816 / 24,716,210,176 |
| `RANGE_FRAG_PLAN_PHASES` plan_s / edge_peeks / parallel_workers | 34.954 / 63 / 32 |
| `RANGE_FRAG_WIRES_PHASES` oversize_scan_s / wires_s | 851.122 / 1,044.071 |
| `RANGE_FRAG_WIRES` runs / order_s / expand_s | 3,474,883,891 / 11,852.483 / 0.000000 |
| `RANGE_FRAG_RUN` wall_s / order_s / expand_s / rows | 1,140.418 / 13,191.835 / 16,080.526 / 10,000,000,000 |
| `RANGE_FRAG_SESSION_PHASES` plan / wires / run / session_wall | 34.954 / 1,052.206 / 1,140.418 / 2,428.932 |
| `RANGE_NATIVE_SELF` helper wall / user / sys / maxrss KiB | 2,433.043 / 50,629.054 / 939.461 / 101,340,980 |
| `BOUNDARY_ASSEMBLE_PROFILE` total_s (chi_generate / chi_count / chi_encode / m5_pwrite / m11 / m13) | 90.480 (8.826 / 8.392 / 19.718 / 0.355 / 1.043 / 2.949) |
| `RANGE_FRAG_ASSEMBLE_HASH` assemble / hash | 90.505 / 6.028 |
| `RANGE_FRAG_COORDINATOR` fold / assemble / hash / post_helper_tail / total_wall | 51.362 / 90.505 / 6.028 / 149.377 / 2,610.267 |
| `range.<g>` walls: 64, min / median / max / sum | 283.359 / 462.064 / 792.728 / 29,997.387 |
| `RANGE_FRAG_SCAN` walls: 64, min / median / max / sum | 169.108 / 323.159 / 602.253 / 21,052.667 |

Work disk (bytes): work/range-fragment total **19,649,841,077** (~18.3 GiB):
`full` 3,948,497,425 (chunk chi 3,230,872,590 + tails 693,357,024 + carries/logs),
`fragments` 7,498,698,125, `wires` 40,833,856, `carries` 12,458,464, `trailer`
368,694,320, `index` 7,780,454,408, `logs` 79,402, `state` 0; retained artifacts
excluding index 11,869,182,190. View scratch peak 7,437,094,933 B (unlinked
file-backed); posting extent 12,534,629,464 B (unlinked file-backed,
`posting_ram=0`). Free space on `/mnt/nvme1n1` before 8,294,804,488,192 B, after
8,249,154,396,160 B (delta 45.65 GB includes the concurrent W22 10 GB arm's own
work on the same filesystem; W23 work itself is 19.65 GB).

## 4. Honest comparison with W17 default/gated and W20 partial

| run | wall s | CPU s | avg cores | max RSS KiB | Route build s | Wires s | run s | session s | assembly s | fold s | total s | pin / cmp |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| W17 arm1 default | 2367.35 | 57,649.05 | 24.35 | 100,946,228 | 205.115 | 890.659 | 1056.252 | 2191.354 | 82.260 | 53.918 | 2367.342 | exact / cmp 0 |
| W17 arm2 gated lookahead | 2239.37 | 55,204.29 | 24.65 | 100,985,036 | 173.968 | 879.731 | 985.564 | 2078.800 | 81.269 | 41.531 | 2239.361 | exact / cmp 0 |
| W20 partial (aborted after wires + range 14) | — | — | — | — | 212.720 | 992.465 | — | — | — | — | — | no full run |
| **W23 combined (this receipt)** | **2610.27** | **56,409.27** | **21.61** | **101,340,980** | **200.909** | **1044.071** | **1140.418** | **2428.932** | **90.480** | **51.362** | **2610.267** | **exact / cmp 0** |

Same work counters (all deterministic): `closed_runs=3474883891`,
`m11_samples_seed=54295061`, `refine_parents=39`, `refine_steps=184`,
`refine_splits=39`, `refined_offsets=3442399914`, `root_offsets=9129290112`,
plan/trailer/pin identical. W23 matches the W20 partial grid counters exactly
(`checked=64 primary_wires=64 fallback=0 ownership=1 closed_runs=3474883891
m11_samples_seed=54295061`, `ONE_EXPANSION_GRID_CERT ops=275219929
after_head=234472723 bytes=636328980`) and its range-14 chunk/writer numbers
exactly (`ordinary=57878365 deferred=109 finish=0 raw=57878474 chunks=884
chi_bytes=67682130`), but W23 completes all 64 ranges, assembly, fold, 64/64
contexts, chunks and canonical `cmp`.

Caveats — W23 is **not** a controlled wall-time comparison:

1. W23 ran with the merged private gates active (one-expansion grid,
   compressed chunk writer/merge, paged directory, lookahead), plus an extra
   `ONE_EXPANSION_GRID_CERT` build (187.8 CPU-s) and grid accumulation
   (`grid_cpu_s=9200.18` vs W20 partial 8623.97, +6.7%), and compressed chunk
   generation/merge. W17 arms had no one-expansion grid and no compressed chunk
   writer; W20 showed ~+22% wall at 1 GB for the one-expansion gate.
2. Shared host load differed: W23 load start/end `60.33 83.93 86.33` →
   `32.83 53.52 73.20` (with a separate W22 full 10 GB arm on `taskset -c 64-127`
   overlapping most of W23); W17 arm1 was `16.56→5.42`, arm2 `5.88→9.51`.
   W23's 21.61 avg cores and +16.6% wall vs arm2 are therefore contended
   observations, not a controlled speedup/regression claim.
3. The main intended wins are exactness and counter behavior: one expansion
   (`scan expand_rows=0`, run 10B rows), 0/64 retained, compressed chi
   **3.23 GB vs 21.42 GB raw (-84.9%, 18.18 GB retained-artifact reduction;
   work `du -sm` 18,742 MB vs W17 36,084 MB)**, and one immutable shared Route
   plan with `plan_builds=1 plan_adopts=64`. At 297 bands the paged directory
   window (839,680 B pinned) is larger than the flat metadata it replaces
   (774,576 B) because the whole 5-page file fits in the 8-page credit; the
   W21 memory win is a larger-band effect, not visible here.

## 5. Verification

Full output in `verification.txt`; raw metrics in `metrics.json` / `metrics.tsv`.

- Product: rc=0, exact pin/size, external `cmp_rc=0`, exact plan/trailer.
- Contract: one Route build, 64/64 contexts `text_at_calls=0`, 0 spool/temp/
  merge-tmp/state files, journal v4 chi-only tail-v2 64 group records.
- One-expansion: checked=64/primary_wires=64/fallback=0/ownership=1,
  closed_runs=3474883891, m11 seed=54295061, scan expand_rows=0/expand_s=0,
  run rows=expand_rows=10,000,000,000, 64/64 scan retained=0 load>slot_cap.
- Chunks: 64/64 writer/merge/chunk reconciliation, 40,877 chunks / 3,230,872,590 B,
  `CHI_CHUNKS_VERIFY exact=1` 64/64 vs W17 raw chi, canonical convert
  byte-identical 64/64, assemble layout/merge/M5/union equal to W17 totals.
- W21 paged: publish/final exact, `plan_builds=1 plan_adopts=64`,
  `plan_resident_bytes=0`, no evictions, no credit violation, digest identical
  publish/final.
- Default compile-gate ignore and 100 MB combined retained/oversize smokes exact.

## 6. 100 GB plan-only paged/lookahead arm

Fresh arm `/mnt/nvme1n1/erikg/w23/plan100g/plan100g-paged-g4G` (script
`gates/pfp_plan_ladder.py --outdir /mnt/nvme1n1/erikg/w23/plan100g --label
plan100g-paged --groups 512 --workers 64 --lanes 64 --target 100000000
--grants 4G --cpus 0-63 --sample 15`), env `PFP_PARALLEL_ROUTE_REFINE=1
PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1` on the
same 4-flag gated binary, inputs `/mnt/nvme2n1/erikg/pile-head100.txt`
(100,000,000,000 B, SHA-256 `de79fe96...`), `/mnt/nvme2n1/erikg/pilemap100`
and `/mnt/nvme2n1/erikg/m5-100g/columns` (parse.u64 25,450,675,904; inverse
25,450,675,904; phrases.ref 49,501,774,200; vocab 117,967,420,633; histogram
2,048). Fresh work; accepted M5 artifacts were not touched.

### Result (rc=0, plan-only; no full 100 GB build)

- Plan: `RANGE_FRAG_PLAN n=100000000001 m=3181334488 jobs=2944 ranges=512
  requested=512 target=100000000`; plan file 49,947 B, SHA-256
  **`d998af3ef946a210a24f712f7e4186eedc5891574c666821a93099caa102d16b`**;
  `journal.state=plan`, `ranges=512`, same identity hashes.
- GNU time: **1:11:16 (4,276.87 s)** wall (helper session 4,004.46 s,
  `RANGE_NATIVE_SELF` wall 4,004.431 s; ~272 s pre-helper input
  checksum/open overhead), user 107,903.44 s + sys 15,186.86 s = 123,090.30
  CPU-s (**28.78 avg cores**, 2878% CPU), **max RSS 213,309,352 KiB (~203.4
  GiB)**; sampled `Pss_Anon=406,896 KiB`, `Pss_File=213,001,876 KiB`,
  `Rss=213,413,176 KiB`, `VmHWM=213,424,312 KiB`; sampled read 45,443,403,776 B
  / write 400,711,372,800 B. Host load 7.91→41.44 (shared host; other
  worktrees active). Retained work `du` = 0.07 MB; View scratch
  74,363,693,677 B and posting extent 145,947,230,464 B were unlinked
  file-backed (`posting_ram=0`). `result.json` free_work delta is 24.73 GB, but
  work itself is 0.07 MB and nvme2n1 free also moved ~82 GB from other host
  jobs (this arm wrote nothing there), so free-space deltas are not attributable
  to this arm alone.
- Capacity/target: `RANGE_NATIVE_PLAN_CAPACITY workers=64
  descriptors=84966237833 grant=4294967296 slots=75595615
  requested_target=100000000 capacity_target=56696711 target=56696711
  action=clamp`; final `RANGE_NATIVE_CAPACITY slots=75324817
  budget_bytes=4294967264 posting_extent=145947230464`.
- Route/plan work: `RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=3779.963863
  cpu_s=111696.345918 maxrss_kib=213309352` (72.9% of wall); `view_s=192.178`
  (`PFP_VIEW_PHASES total_s=187.441`: census 32.568, scatter 38.845, plcp
  113.067, rmq 2.370), `route_s=3587.751`; `PFP_RADIX w=237 buckets=94257
  ranges=2944 max_bucket=56694283 depth_passes=236 grant=4294967296
  census_bytes=447470549413 refined_offsets=109446933823
  census_posting_bytes=194095550440 posting_extent=145947230464
  root_offsets=84966237833 target=56696711`; `PFP_RADIX_PHASES
  root_census_s=33.255 root_encode_s=346.792 refine_s=3202.750
  refine_decode_s=1506.340 refine_encode_s=1694.197 refine_parents=539
  refine_steps=3032 refine_splits=539 final_bands=2944 max_depth=237`;
  `RANGE_FRAG_PLAN_PHASES plan_s=187.814 edge_peeks=511 parallel_workers=64
  max_in_flight=64`; `RANGE_FRAG_SESSION_PHASES session_wall_s=3970.016`.
- Paged Route directory / shared plan: publish `bands=2944 team=64 pages=46
  page_bytes=331776 file_bytes=15265792 flat_metadata_bytes=15214592
  cache_pages=8 credit_bytes=2654208 fd_used=1 fd_peak=2 digest=a73ccab809f42c41
  publish_s=2.336248 released_bytes=15214592`; final `lookups=10365
  page_hits=10185 page_loads=180 evictions=172 page_read_bytes=59719680
  max_cached_pages=8 pinned_peak_bytes=2654208 verify_pages=0 plan_builds=1
  plan_adopts=0 plan_jobs=2944 plan_resident_bytes=0 plan_from_bands=1`
  (plan-only has no LaneEngine, so `plan_adopts=0` as in W21);
  `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=2944
  resident_bytes=0 publishes=1`. The 46-page directory is larger than the
  15.21 MB flat metadata (15.27 MB file) but only 2.65 MB (8 pages) is pinned
  and 172 page evictions occurred; no credit/verify refusal.
- Lookahead/parallel: `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128
  generations=3 bin_cap=513 parents=452 passes=452 stops=102 open_windows=1
  gen_fallbacks=0 digit_fallbacks=349 extra_decodes=102 max_children=257
  look_bytes=920576`; `PFP_ROUTE_PARALLEL mode=lookahead team=64 pool=64
  credit_budget_min=4267877936 credit_configured=4269933040
  credit_peak=19260288 waves=4 max_wave=261 window=8 windows=69 max_window=8
  extent_reserve_peak=6402121952 extent_credit=0 splits=539 jobs=34496
  log_events=0 fallback=0`.

### Plan SHA vs M5 (exact diff and reason)

`plan_sha=d998af3e...` does **not** equal the M5 100 GB plan
`dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8`. Exact
reason: this arm used **grant/cap 4 GiB/lane** (`4294967296`) as requested;
M5's 100 GB reference used **1 GiB/lane** (`1073741824`; see
`plan100g/m5-reference.txt`, M5 `command.txt` and its journal
`basis_plan_sha256=dfdc4285...`). The grant changes the capacity clamp target
(`13,682,832` at 1 GiB vs `56,696,711` at 4 GiB), so the plan header changes
from `H 100000000001 3181334488 12372 512 100000000 64 1073741824 1073741824`
to `H 100000000001 3181334488 2944 512 100000000 64 4294967296 4294967296`
and the job count changes 12,372→2,944; all 513 header+range lines differ
(1 common line: `XSAFRAGPLAN1`), both files have 514 lines and same
n/m/ranges/requested/target/workers; sizes 50,390 B vs 49,947 B. This matches
the W21 10 GB ladder where 1 GiB and 4 GiB plans also differ
(`cf97a5b0...` vs `ac0f1723...`). A 1 GiB 100 GB arm (which would exercise
the M5 plan comparison) was **not** run: at 10 GB, 1 GiB plan-only is ~1.9×
the 4 GiB wall and M5's 100 GB 1 GiB Route alone was 8,555.6 s; the 4 GiB arm
already took 1:11:16 and the turn budget did not permit a second full
refinement (~1.5–3 h projected). Full diff evidence:
`plan100g/plan-diff-vs-m5.txt`.

## 7. Files

- `README.md`, `commands.txt`, `host.txt`, `load-concurrency.txt`,
  `sha-cmp.txt`, `verification.txt`, `metrics.tsv`, `metrics.json`,
  `identity.txt`, `chi-unit-selftest.stdout.log`.
- `identity/`: version JSON/txt, xsa hashes, bundle verifies, build logs/times,
  load/start/end.
- `smoke/`: 100 MB combined retained and oversize stage logs/time/pins, default
  100 MB launch `XSA_IDENTITY`.
- `arm-10g/`: command/time/stdout/stderr, stages/assemble/fold logs, journal,
  groups, range-plan, index sha256, cmp, contexts, spool, phases, du, chunk
  verify/convert logs, load/free/start/end, inputs.
- `scripts/verify_10g.py`: receipt checker used for all 10 GB assertions.
- `plan100g/`: command, result.json, time, stages, journal, range-plan,
  plan-sha256, plan-diff-vs-m5, m5-reference, phases, metrics.tsv, load/free
  logs (section 6).
