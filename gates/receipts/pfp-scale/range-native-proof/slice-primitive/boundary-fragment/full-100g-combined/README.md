# W37: real full 100 GB combined product gate on main 950ecb5b (all four private gates active)

Base: `main` `950ecb5bc8f46dec30a3310fde5d3ab58e851932` ("merge: integrate
W29 + W32 lexical superband paths (W34)"). Isolated worktree only; **no
production code edits**; receipt commit only; no push/merge; no
Emender/Tier-2/Architecture-B edits; no accepted M5 artifact was overwritten,
deleted, or modified (read-only reference `cmp` and read-only raw chi
references only).

This lane executes the **full 100 GB product build** with every merged private
compile/runtime gate active: one-expansion grid, compressed chi chunks,
parallel Route + lookahead, and paged Route directory/construction. It closes
the W31 gap (plan-only) and the M5 gap (default-only full run). The full gate
completed with `rc=0`, the exact canonical pin `312958d1...`, size
69,146,841,904 B, external `cmp_rc=0`, 512/512 contexts `text_at_calls=0`, one
Route build, no spool/temp/state leftovers, one row expansion, journal
v4/chi-only/tail-v2 with 512 group records, byte-reconciled compressed chi
chunks verified against M5's raw chi on all 512 ranges, and the paged
directory/construction/shared immutable plan active.

## 0. Gates and identity

Fresh gated build from clean `git=950ecb5bc8f46dec30a3310fde5d3ab58e851932`
(`dirty=false` at build; receipt files were staged outside the worktree during
the build), `CARGO_TARGET_DIR=/tmp/w37-target-gated`, with all four private
compile gates:

```
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

`xsa/build_tools.py` maps these to `-DONE_EXPANSION_PROTOTYPE`,
`-DPFP_PARALLEL_ROUTE_REFINE`, `-DPFP_COMPRESSED_CHI_CHUNKS`,
`-DPFP_PAGED_ROUTE_DIRECTORY`. Build wall 4:10.11 (user 398.92 s, sys 35.26 s,
max RSS 3,260,620 KiB).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=950ecb5b... dirty=false source_sha256=7ff70739688e103b1b56198df114ba33b0eeaaadb9eb024e2d4ae623d5d59b06 bundle=a83ea2504870a4ada45273e89112913c8c61824e4edb831cdc7085ec585d63ee` |
| binary SHA-256 | `34cfa6f6971d933680a9715ebd6b87a26a4a7c7aaa6de56e00b3df3275496d1a` |
| bundle (SHA-256 of MANIFEST) | `a83ea2504870a4ada45273e89112913c8c61824e4edb831cdc7085ec585d63ee` |
| manifest verify | 49 files checked, 0 mismatches (`identity/bundle-verify-gated.txt`, build-output bundle) |
| selected stage hashes | range_fragment `e57d39a6...`, range_native `5b54f804...`, pfp_rows `7a5df218...`, pfp_parse `9e9f27fb...`, xsa_finish `488b81bb...` |
| source digest / build log | `identity/build-gated.log`, `identity/build-gated.time.txt`, `identity/MANIFEST-build.sha256` |

`chi_witness_chunks_test` was compiled from current main with
`-DPFP_COMPRESSED_CHI_CHUNKS` and its selftest passed:
`CHI_CHUNKS_SELFTEST_PASS roundtrips=108 determinism=136 queries=2400
refusals=22 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025
cursor_merges=7060 append_merges=6 append_determinism=4`
(`logs/chi-unit-selftest.stdout.log`).

Run time env (identical to W23/W31 full-gate semantics):
`ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64
PFP_PAGED_ROUTE_DIRECTORY=1`.

## 1. Full 100 GB product gate

Exact command (`logs/command.sh`), fresh work/output under
`/mnt/nvme1n1/erikg/w37/100g-combined`, pinned `taskset -c 0-63`
(64 distinct physical cores; no 0-127 expansion was needed or used; record:
`0-63`), GNU `/usr/bin/time -v`, detached under `setsid nohup` with wrapper /
time / xsa / helper PID files and a 60 s sampler + waiter:

```
taskset -c 0-63 /usr/bin/time -v -o .../logs/arm-time.txt \
  /tmp/w37-target-gated/release/xsa build \
  --pfp /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme2n1/erikg/m5-100g/columns \
  --range-native-work /mnt/nvme1n1/erikg/w37/100g-combined/work \
  --range-native-fragments --range-native-groups 512 --range-native-workers 64 \
  --range-native-expand-lanes 64 --range-native-target 100000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha 312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542 \
  --expected-size 69146841904 \
  -o /mnt/nvme1n1/erikg/w37/100g-combined/out/index
```

Inputs (verified read-only; identity in journal):

- raw `/mnt/nvme2n1/erikg/pile-head100.txt`: 100,000,000,000 B,
  `de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd`.
- map `/mnt/nvme2n1/erikg/pilemap100`: `seps.bin` 66,494,092 B,
  `daab7cf7ab5772b3ef56ca32fe6428a8df5759ec962069aefb8325cda283f4d4`.
- columns `/mnt/nvme2n1/erikg/m5-100g/columns`: parse.u64 25,450,675,904;
  inverse 25,450,675,904; phrases.ref 49,501,774,200; vocab 117,967,420,633;
  histogram 2,048 (hashes in `logs/journal-summary.json`).
- read-only canonical reference:
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  (69,146,841,904 B, mtime 2026-12-03 13:02:45; not modified).
- read-only raw chi reference per range for chunk verification:
  `/mnt/nvme1n1/erikg/m5/100g-w64-L64/work/range-fragment/full/range.<g>/chi`
  (M5 accepted work; not modified).

Run UTC start `2026-12-18T06:48:59Z` → end `2026-12-18T11:05:33Z`. PIDs:
wrapper 3385341, `/usr/bin/time` 3385346, xsa driver 3385347, helper
`range_fragment` 3387280. Sampler samples `logs/samples.tsv` (255 samples,
06:49:02–11:06:06).

### Exact result

- `rc=0`; `RANGE_FRAG_DONE index=/mnt/nvme1n1/erikg/w37/100g-combined/out/index
  bytes=69146841904 sha256=312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542
  ranges=512 plan_sha256=dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8`.
- External `sha256sum`: `312958d1...` (`logs/index.sha256`), exact size
  69,146,841,904 B.
- **External `cmp_rc=0`** against the certified reference container
  (`logs/cmp.txt`, 26.7 s).
- Plan `dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8`
  (50,390 B) and trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) are **byte-identical to M5** (`cmp_rc=0` vs
  `/mnt/nvme1n1/erikg/m5/100g-w64-L64/evidence/range-plan.txt` and M5 work
  `trailer`; `logs/plan-trailer.sha256`).
- GNU time: **4:16:33 wall (15,393 s)**; user 643,083.70 s + sys 36,342.76 s
  = 679,426.46 CPU-s (**44.14 avg cores**, 4413% CPU); **max RSS
  258,916,512 KiB (~246.9 GiB)**; minor/major faults 5,893,803,932 /
  149,300,884; FS input/output 512 B blocks 1,460,626,352 / 2,559,214,080;
  exit status 0.
- Driver decomposition (`logs/arm-stderr.log`, `logs/stages.stderr`):
  pre-helper 206.213 s (`helper_exit_s 14,363.497 - helper_session_wall_s
  14,157.284`), helper session 14,157.284 s, post-helper tail 1,030.239 s
  (fold 289.069 + assemble 674.348 + hash 46.804 + group/context 20.018),
  coordinator total 15,393.736 s.
- Helper `RANGE_NATIVE_SELF`: wall 14,156.995 s, user 595,981.672 s + sys
  31,757.107 s = 627,738.78 CPU-s, maxrss 258,916,512 KiB, read
  655,360,008,192 B / write 1,234,044,944,384 B (rchar/wchar; view scratch
  and postings were unlinked file-backed, `posting_ram=0`).

## 2. Contract checks

All asserted by `scripts/verify_100g.py`; raw output in `logs/verification.txt`.

- **One Route build**: exactly one `RANGE_FRAG_ROUTE_BUILD builds=1
  wall_s=2624.894590 cpu_s=85333.790278 maxrss_kib=213914400`; zero
  `PFP_ROUTE_PARALLEL_FALLBACK` / `PFP_ROUTE_REFINE_REFUSED` /
  `PFP_ROUTE_DIRECTORY_REFUSED` / `PFP_ROUTE_CONSTRUCTION_REFUSED` /
  `PFP_ROUTE_LOOKAHEAD_REFUSED` / `ONE_EXPANSION_GRID_FALLBACK` /
  `ONE_EXPANSION_GRID_UNSUPPORTED` lines.
- **Contexts**: 512/512 `full/range.<g>/context.stderr` contain one
  `SIDEBAND_TIME` and `text_at_calls=0` (`logs/contexts.txt`).
- **No spool/scratch**: zero files matching `rows.*`, `sideband.*`,
  `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`, `*.tmp`, `*.temp`,
  `*.tmp-range-fragment`, `.route-dir-*` (`logs/spool-files.txt`, 0 bytes);
  `state/` empty; no `group` artifact under `full/range.*`; 512
  `RANGE_FRAG_RANGE_RECORDED` driver lines (512/512).
- **Journal**: `format=xsa-range-fragment-v4`, `state=complete`, `ranges=512`,
  `writer_mode=chi-only`, `tail_contract=xsa-range-tail-v2`; `groups.count=512`;
  `groups.ndjson` has 512 records `g=0..511`, every record
  `writer_mode=chi-only` and no `group` key; `logs/journal.json`
  (340,169 B), `logs/journal-summary.json`, `logs/groups.ndjson` (541,439 B,
  sha `d0edc201e0c75bade15d70d72f2de8c91d7919470438905b0bcff1d0771b9d4b`).
- **One row expansion**:
  - `RANGE_FRAG_WIRES ranges=512 runs=31381597694 fresh=430 open=81
    wires_s=5637.515386 order_calls=12372 order_desc=84966237833
    expand_rows=0 order_s=158182.847887 expand_s=0.000000`;
    `RANGE_FRAG_WIRES_PHASES oversize_scan_s=4256.812943`, `wires_s=5637.515386`.
  - `RANGE_FRAG_RETAIN ranges=512 lanes=64 batches=1 oversize_batches=1
    slot_cap=18191360 total_slot_capacity=1164247040 retained_ranges=0
    nonretained_ranges=512 replayed=0 replay_rows=0`.
  - 512/512 `RANGE_FRAG_SCAN` lines `retained=0`, `load` min 134,979,388 /
    max 184,281,781 `> slot_cap=18191360`.
  - `RANGE_FRAG_RUN ranges=512 lanes=64 rows=100000000000 order_calls=12372
    order_desc=84966237833 expand_rows=100000000000 order_s=163107.931020
    expand_s=183298.631448 wall_s=5792.144719`.
  - scan 0 + run 100,000,000,000 = **row_expansions=1**.
  - `ONE_EXPANSION_GRID enabled=1 ranges=512 checked=512 fallback=0
    primary_wires=512 exact_jobs=0 exact_desc=0 exact_mass=0 rows=100000000001
    local_runs=31381597775 closed_runs=31381597694 ownership=1
    m11_samples_seed=490337464 position_reads=0 cache_verify_mismatches=0
    order_desc=84966237833 order_monotonic_checks=84966225461
    run_seam_calls=65001279634 run_position_reads=32176717388
    run_lce_calls=15218291341 run_prev_lcp_calls=11188955498
    homog_tie_endpoint_successor_probes=8550489696
    homog_tie_second_tail_probes=222831727 run_seam_slot_cached=65001267262
    sweep_witness_raises=32176715348 grid_cpu_s=99666.551075
    cert_ops=2589075429 cert_bytes=6362668980 cert_cpu_s=1365.992608`.
    `closed_runs=31381597694` equals Wires `runs` and chunk writer total
    `events`; stride-64 `(31381597694-1)//64+1 = 490337464` equals m11 seed
    exactly.
  - `ONE_EXPANSION_GRID_CERT ops=2589075429 after_head=2062573925
    bytes=6362668980 cpu_s=1365.992608`.
- **Compressed chi chunks and canonical reconciliation**:
  - 512/512 `ONE_EXPANSION_WRITER` (`state_ok=1 carry_ok=1`) and 512/512
    `ONE_EXPANSION_CHUNK_MERGE`; per-range merge `ordinary/deferred/finish/raw/
    unique/chi_bytes` equals writer and `chi_bytes == full/range.g/chi` size;
    sums `events=31381597694 ordinary=24185279495 deferred=59706 finish=3
    total=24185339204`; 512/512 `XSA_FINISH_CHI_CHUNKS` writer lines (phase 1)
    sum chunks **369,291**, bytes **38,405,435,730**.
  - Chunk artifacts: **369,291 chunks**, chunk bytes **38,405,519,588** vs raw
    u64 bytes **193,482,713,632** (saved **155,077,194,044**, 80.15%, ratio
    **5.037x**). Per-range chunk headers raw==unique sum **24,185,339,204**
    equals merge raw sum, layout raw, `BOUNDARY_FULL_M5 raw` and
    `XSA_CHI_UNION_SORTED raw/distinct`; header mismatches 0.
  - `XSA_CHI_CHUNKS_LAYOUT fragments=512 raw=24185339204
    fragment_unique_sum=24185339204 chunks=369291 chunk_bytes=38405519588
    raw_bytes=193482713632 saved_bytes=155077194044`;
    `XSA_CHI_CHUNK_MERGE fragments=512 chunks=369291 ranges=64 windows=32768
    max_active=512 max_block_bytes=3840 cursor_buffer_credit_bytes=251658240
    budget_bytes=1006632960 reader_fds=512`;
    `XSA_CHI_UNION_SORTED fragments=512 ranges=64 raw=24185339204
    distinct=24185339204 duplicates=0 min_range=372504954 max_range=381246208
    external=1`; `BOUNDARY_FULL_M5 fragments=512 raw=24185339204
    chi=24185339204 overlaps=0 bytes=12194502226 union=external_sorted`
    (raw/distinct/overlaps/bytes identical to M5's `BOUNDARY_FULL_M5`).
  - **Canonical chunk verify against M5 raw chi per range**:
    `chi_witness_chunks_test verify` on all 512 ranges produced
    `CHI_CHUNKS_VERIFY ... exact=1` 512/512 (`logs/chunk-verify.txt`), raw_count
    equal to chunk header/merge raw count.
  - **Canonical convert from M5 raw chi**:
    `chi_witness_chunks_test convert` on all 512 ranges was byte-identical to
    the produced chunk files (`BYTE_IDENTICAL sha256=...` 512/512,
    `logs/chunk-convert.txt`, `convert-rc=0`).
  - Note: the compression ratio is lower at 100 GB (5.04x) than W23's first
    10 GB (6.63x) with the same 8-byte values: measured, not explained here;
    chunk count scales 9.03x with raw values (40,877 -> 369,291).
- **Parallel Route + lookahead**:
  - `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128 generations=3 bin_cap=513
    parents=2137 passes=2137 stops=554 open_windows=2 gen_fallbacks=399
    digit_fallbacks=1581 extra_decodes=554 max_children=257 look_bytes=920576`
    (identical fields to W26/W31).
  - `PFP_ROUTE_PARALLEL mode=lookahead team=64 pool=64
    credit_budget_min=1058776400 credit_configured=1058776400
    credit_peak=152494080 waves=377 max_wave=897 window=8 windows=708
    max_window=8 extent_reserve_peak=5017807112 extent_credit=0 splits=3053
    jobs=195392 log_events=64 fallback=0` (identical to W31).
- **Paged Route directory + construction + shared immutable plan**:
  - `PFP_ROUTE_DIRECTORY phase=publish version=1 magic=XRPAGED1 bands=12372
    team=64 page_bands=64 pages=194 page_bytes=331776 file_bytes=64368640
    flat_band_bytes=593856 flat_layout_bytes=63344640 flat_metadata_bytes=63938496
    cache_pages=8 credit_bytes=2654208 plan_cache_jobs=4096 fd_used=1 fd_peak=2
    digest=e5f76391bf55e84e lexical_order=1 publish_s=0.264994
    released_bytes=63938496`.
  - `PFP_ROUTE_DIRECTORY phase=final ... bands=12372 pages=194
    lookups=187113 page_hits=149598 page_loads=37515 evictions=37507
    page_read_bytes=12446576640 max_cached_pages=8 pinned_peak_bytes=2654208
    verify_pages=0 fd_used=1 fd_peak=2 plan_builds=1 plan_adopts=128
    plan_jobs=12372 plan_resident_bytes=0 plan_from_bands=1
    digest=e5f76391bf55e84e` — one plan build and 128 adopts (64 lanes ×
    scan+run emits); no per-lane re-plan; directory digest equals W31's
    `e5f76391bf55e84e`.
  - **W25 paged construction** (`PFP_ROUTE_CONSTRUCTION phase=final version=1
    magic=XRCONS01 mode=wave`): `bands_in=1566 bands_out=12372 team=64
    page_bands=64 pages_in=25 pages_frontier=16 pages_out=194 page_bytes=331776
    payload_bytes=330752 file_extent_bytes=77971456 touched_bytes=77639680
    cache_pages=8 credit_bytes=2654208 window_credit_bytes=2654208
    work_credit_bytes=12109056 work_required_bytes=12109056 frontier_reserved=1024
    frontier_peak=902 wave_peak=902 lookups=96207 page_hits=94873
    page_loads=1125 evictions=1326 page_read_bytes=373248000
    page_write_bytes=191434752 pages_written=577 max_cached_pages=8
    cached_peak_bytes=2654208 pinned_peak_bytes=0 fd_used=1 fd_peak=1
    input_digest=e31822ef350fa806 output_digest=823f5c3f9525e837
    order_digest=e1afc02c8ce21be7 bounded_floor_bytes=15048144
    lexical_order=1` — all fields identical to W31.
  - `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=12372
    resident_bytes=0 plan_cache_jobs=4096 plan_cache_credit=294912
    plan_tail_credit=72 plan_tail_bytes=0 slots=18191360 decodes=84966237833
    publishes=1`.
  - Route floor: 487 `PFP_ROWS_FLOOR phase=route` lines, 486 carry
    `construction_window=2654208 construction_working=12109056`; max route
    anonymous floor **15,236,624 B** (W26 flat was 101,371,824 B; -84.97%,
    same as W31). 129 bounded emit floor lines max anon **52,003,748 B** with
    `directory_window_bytes=2654208 shared_plan_cache_bytes=294912
    shared_plan_tail_bytes=72`.

## 3. Phases, wall/CPU/RSS/PSS and work disk

| quantity (seconds unless noted) | W37 full 100 GB combined |
|---|---:|
| GNU time wall | **15,393** (4:16:33); coordinator total 15,393.736 |
| CPU user + sys | **679,426.46** (643,083.70 + 36,342.76) |
| average cores (CPU/wall) | **44.14** (GNU 4413%) |
| max RSS (GNU time / helper) | **258,916,512 KiB (~246.9 GiB)**; sampled peak 258,882,628 KiB at 08:36:10 |
| PSS observed (View / Route radix) | anon 25,820 / file 212,667,822 KiB at View; anon 166,628 / file 213,410,128 KiB at Route radix (Route phases 166,636 / 213,410,256) — no dedicated 15 s smaps sampler in scan/run; see caveat |
| pre-helper (input hash/open) | 206.213 |
| helper session (`RANGE_NATIVE_SELF`) | 14,156.995 wall; user 595,981.672 + sys 31,757.107 |
| post-helper tail | 1,030.239 (fold 289.069, assemble 674.348, hash 46.804, group/context 20.018) |
| View phases total | 182.628 (census 30.882 / scatter 40.664 / plcp 107.901 / rmq 2.576) |
| View scratch peak | 74,363,693,677 B (unlinked file-backed; same as W23/W26/W31) |
| Route build builds=1 wall / CPU / maxrss KiB | 2,624.895 / 85,333.790 / 213,914,400 |
| Route phases view_s / route_s / route_wall_s | 188.396 / 2,436.349 / 2,624.895 |
| Route phases root_census / root_plan / root_encode / refine | 28.169 / 0.079 / 400.503 / 2,003.001 (decode 1,060.181, encode 926.060) |
| refine parents / steps / splits / refined_offsets / root_offsets | 3,053 / 14,399 / 3,053 / 192,390,850,170 / 84,966,237,833 |
| radix w / buckets / max_bucket / depth_passes / ranges | 619 / 319,863 / 13,675,619 / 618 / 12,372 |
| census_bytes / posting_read_bytes / posting_extent (peak) | 615,677,256,261 / 386,468,624,272 / **166,727,913,296** (`posting_ram=0`) |
| slots preliminary -> final | 18,243,776 -> **18,191,360** (capacity target 13,682,832; requested 100,000,000) |
| plan phase (`RANGE_FRAG_PLAN_PHASES`) | 48.353; edge_peeks 511; parallel_workers 64; max_in_flight 64 |
| Wires phases oversize_scan / wires_s | 4,256.813 / **5,637.515** (lanes 64, ranges 512) |
| Wires order_s / expand_s / runs | 158,182.848 / 0.000000 / 31,381,597,694 |
| Run wall_s / order_s / expand_s / rows | **5,792.145** / 163,107.931 / 183,298.631 / 100,000,000,000 |
| Session phases plan/wires/run/session_wall | 48.354 / 5,642.851 / 5,792.241 / 14,112.545 |
| Fold (`RANGE_FOLD`, BALANCED_FOLD) | 289.069; tails 512; bytes 2,305,821,176; contract tail-v2; acc 4,252,773,328 B |
| Assembly (`RANGE_FRAG_ASSEMBLE_PHASES`) | 674.301; `BOUNDARY_ASSEMBLE_PROFILE` total 674.297 (ingest 402.283, chi_generate 90.927, chi_count 45.581, chi_encode 92.565, m13 96.396, finish 9.177, m20 1.202) |
| Post-assembly hash | 46.804 |
| Group hash/commit/verify | 17.470 / 1.078 / 0.000 (8 workers, 16 batches, 2,048 files, 110,210,425,816 B) |
| Per-range `RANGE_FRAG_SCAN` walls (512) min/median/max/sum | 277.278 / 487.556 / 892.009 / 257,862.464 |
| Per-range `RANGE_FRAG_RANGE` walls (512) min/median/max/sum | 413.121 / 674.444 / 1,075.704 / 353,188.406 |
| GNU time stats | minor 5,893,803,932 / major 149,300,884 faults; FS inputs 1,460,626,352 / outputs 2,559,214,080 512 B blocks |

Work disk (bytes): fresh work `work/range-fragment` total **114,314,409,468**
(~106.5 GiB, `du -sm` 109,032 MB):

- `full` 44,151,791,363 = chunk `chi` **38,405,519,588** + tails **4,253,783,352**
  + `chi-carry` 744,542,176 + `writer-carry` 747,385,568 + per-range logs
  560,679;
- `fragments` **66,806,580,700**;
- `wires` 299,915,552;
- `carries` 748,810,208;
- `trailer` **2,305,821,176**;
- `logs` 499,409; `state` 0;
- output `out/index` **69,146,841,904** (~65.9 GiB).
- Retained work + output = **183,461,251,372 B** (~170.9 GiB).
- M5-definition working disk (columns 218,370,548,689 + View scratch
  74,363,693,677 + posting extent 166,727,913,296 + retained range artifacts
  114,314,409,468 + output 69,146,841,904) = **642,923,407,034 B** (642.92 GB
  decimal; 598.77 GiB; 573.78 GB excluding output) — inside W31's projected
  633.1–656.0 GB including output.
- Free `/mnt/nvme1n1` before 8,210,283,380,736 B (06:49Z) -> after
  8,026,680,778,752 B (11:06Z), delta **-183,602,601,984 B**; minimum sampled
  7,928,314,458,112 B at 10:42:49Z (includes live work + partial output and
  shared-host churn; retained own work+output 183.461 GB). Free `/mnt/nvme2n1`
  before 5,255,917,453,312 -> after 5,255,895,912,448 B (delta -21.5 GB from
  other host jobs; W37 wrote nothing there).
- Host load: before arm `7.44 8.28 11.60`, after arm `74.27 84.35 87.18`,
  sampled load1 first/peak/last `7.44` / **148.05** (10:35:43Z) / `~74`.
  Concurrent external work: W33 `lexical_superband_full_gate`/`lab` at start
  and heavy external `wfmash`/`bwa-mem2`/`odgi` genotype-human jobs at end
  (`logs/concurrent-*`, `logs/load-concurrency.txt`). No other 64-lane xsa
  range build was launched by this lane. Timings are shared-host upper bounds.

## 4. Updated one-day math and honest comparison

One-day Pile (86,400 s for 1.31 TB) requires 15.14M input positions/s, i.e. a
**6,606 s** 100 GB-equivalent budget (W31's formula/same inputs).

| evidence | wall (s) | vs 6,606 s budget | linear Pile | input positions/s |
|---|---:|---:|---:|---:|
| M5 100 GB full default (baseline) | 20,983 | 3.18x | 3.18 days | 4.77M |
| W37 100 GB full 4-gate combined | **15,394** | **2.33x** | **2.33 days** (~56.0 h) | **6.50M** |
| W37 Route build | 2,624.9 | 0.40x | 0.40 days | — |
| W37 Wires (scan) | 5,637.5 | 0.85x | 0.85 days | — |
| W37 Run (replay/2nd pass) | 5,792.1 | 0.88x | 0.88 days | — |
| W37 Wires + Run | 11,429.7 | 1.73x | 1.73 days | — |
| W37 assembly + fold + hash | 1,010.2 | 0.15x | 0.15 days | — |
| W31 100 GB 1 GiB plan-only | 3,096.71 | 0.47x | 0.47 days | 32.29M |
| W26 100 GB 1 GiB plan-only | 8,047.99 | 1.22x | 1.22 days | — |
| W23 10 GB combined (100 GB linear) | 26,103 | 3.95x | 3.95 days | — |

Honest reading:

- The full gated gate is **1.36x faster than M5** (20,983 -> 15,394 s; CPU
  782,961 -> 679,426 s; avg cores 37.31 -> 44.14; Route 8,555.6 -> 2,624.9 s,
  3.26x). The win is concentrated in Route (W27+W25) plus assembly
  (830.1 -> 674.3 s) and packaging/fold.
- Wires+Run is now **74.25% of total wall** (11,429.7 / 15,393.7 s) and alone
  exceeds the one-day budget (1.73x). Wires 5,637.5 s is +23.6% vs M5's
  4,559.5 s while Run 5,792.1 s is -2.2% vs M5's 5,920.9 s; this run's
  scan/run were under heavy external load (load peak 148.05), so the Wires
  increase is a contended observation, not a controlled regression claim.
- The one-day Pile remains **blocked by the full-pipeline wall** (2.33x
  budget linear; Wires+Run alone 1.73x) — plus the previously recorded
  disk/repair-cap blockers (Pile working disk projected 8.51–8.81 TB and
  repair cap 1,048,576 vs M5 88,612 at 100 GB). Route alone (0.40x) and the
  W31 plan (0.47x) are inside budget; the full product is not.
- Logical parity holds with W31 plan: plan sha/bytes identical, bands
  12,372, w=619, depth_passes=618, splits 3,053, jobs 12,372, offsets,
  slots, census/posting bytes, lookahead/parallel structural fields,
  construction fields and directory digest all match. Full-run-only values
  (plan_adopts=128 vs 0, directory lookups 187,113/pages 37,515/evictions
  37,507, grid counters) are new evidence.
- Caveats: PSS was only sampled by the existing scoreboard at View and Route
  (anon 25,820/166,628 KiB; file 212,667,822/213,410,128 KiB); scan/run/assembly
  PSS was not sampled by a dedicated smaps sampler (only RSS samples/GNU
  max RSS). Shared-host load and external genotype-human jobs mean wall
  ratios are not a controlled speedup measurement; exactness and counters
  are deterministic and independently checked.

## 5. Verification and reproduce

`scripts/verify_100g.py` asserts every item above against the retained arm
logs and `metrics/metrics.json` (output `logs/verification.txt`):

```
python3 scripts/build_metrics.py \
  --arm /mnt/nvme1n1/erikg/w37/100g-combined --outdir metrics
python3 scripts/verify_100g.py \
  --arm /mnt/nvme1n1/erikg/w37/100g-combined --receipt . \
  --metrics metrics/metrics.json | tee logs/verification.txt
```

Chunk canonical verification (`logs/chunk-verify.txt`, `logs/chunk-convert.txt`)
was run with `chi_witness_chunks_test` compiled from current main
(`scripts/chi_witness_chunks_test`), reading M5 raw chi per range only:

- `verify` 512/512 `exact=1` (relative paths in logs point at M5
  `/mnt/nvme1n1/erikg/m5/100g-w64-L64/...`; read-only).
- `convert` 512/512 byte-identical to produced chunk files (`BYTE_IDENTICAL`).

Raw logs copied into `logs/`; identity in `identity/`; metrics in
`metrics/metrics.json` / `metrics/metrics.tsv`; chunk/verify/convert logs in
`logs/`; contexts/spool/journal/phases/load in `logs/`.

## 6. Files

- `README.md`, `logs/verification.txt`, `logs/command.sh`, `logs/sampler.sh`,
  `logs/waiter.sh`, `logs/samples.tsv`, `logs/arm-time.txt`,
  `logs/arm-stdout.log`, `logs/arm-stderr.log`, `logs/arm-rc.txt`, PID/UTC
  files.
- `identity/`: `version.json`, `version.txt`, `xsa.sha256`, build log/time,
  `MANIFEST-build.sha256`, `bundle-verify-gated.txt`, chi unit build log.
- `logs/`: stages/assemble/fold std/stderr, journal.json + journal-summary,
  groups.ndjson, range-plan.txt, contexts.txt, spool-files.txt, phases.txt,
  load-concurrency.txt, samples.tsv, free/load/concurrent snapshots,
  inputs.txt, work-du-bytes/mb, chunk-verify/convert, cmp/index/plan-trailer
  sha, chi-unit selftest.
- `metrics/`: metrics.json, metrics.tsv.
- `scripts/`: build_metrics.py, verify_100g.py, verify_bundle.py,
  chi_witness_chunks_test.

## 7. Remaining gaps / blockers

1. **One-day Pile wall still blocked**: full 100 GB 4-gate gate is 15,394 s
   (2.33x the 6,606 s budget); Wires+Run 11,430 s alone is 1.73x. Route
   (0.40x), assembly+fold+hash (0.15x) are inside budget.
2. **Wires scan (+23.6% vs M5)**: contended observation under external load
   peak 148.05; needs a quieter paired 100 GB rerun to separate W25/W27 path
   effects from host contention (W37 Wires 5,638 s vs M5 4,560 s; Run 5,792 s
   vs M5 5,921 s).
3. **PSS sampling gap**: no dedicated 15 s `/proc/<pid>/smaps_rollup` sampler
   during scan/run; PSS available only from the View/Route scoreboard lines
   and RSS from GNU time/sampler. RSS peak and exactness are unaffected.
4. **Chunk compression ratio at 100 GB** is 5.04x vs W23 10 GB 6.63x (measured;
   chunk count scales 9.03x with raw values). Not a correctness issue; the
   cause of the lower bits/value ratio was not investigated in this gate lane.
5. **Inherited blockers**: root_encode regression (100 GB W31 513.7 s -> W37
   400.5 s with lower shared load; needs paired measurement), directory
   digest differs from W26 (`e5f76391bf55e84e` vs `80d9053560aa03f1`, same as
   W31; plan/output parity exact), 1.31 TB Pile working disk projected
   8.51–8.81 TB vs free volumes and repair cap policy (W19 cap 1,048,576 vs
   M5 88,612 at 100 GB). No production change was made in this lane.
