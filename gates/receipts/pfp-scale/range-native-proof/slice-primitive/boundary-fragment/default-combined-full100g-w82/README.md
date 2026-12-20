# W82: fresh ordinary-default full 100 GB exact gate on merged main `41ddabf5`

Base: `main` `41ddabf5994c9d48b75cf64a0a17a3f5f033ea9b` ("docs: record W76 full
gate"), which carries the W70-W76 baseline (fragment v3 m13 24-byte staging +
direct m1, W71 parallel lift expand, W72 compact carry ledger, W73 bounded
tail-v2 fold, W74 bounded chi-union FdCache, W75 vocab direct-output / parallel
root census, W60-W68) **plus** the post-W76 merged lanes W79 (mapped Route
payload writes + adaptive encoder rung), W80 (parallel View compact-typemeta
census + parse root-scatter cap) and W81 (Wires+Run pipeline overhead
reductions), with the W78 Architecture-B token-space prototype merged in the same
tree. Isolated worktree only; **no production edits**; receipt commit only; no
push/merge; no Emender/Tier1/Tier2/Architecture-B edits; no accepted artifact
modified or deleted. The build is the **fresh clean ordinary default** (no
`XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`; W78's `tokenizers 0.22.2`
dependency is compiled into the binary), and the run is the **ordinary default
`xsa build` command shape** (no `--pfp`, no internal `--range-native-*`, no
`--expected-sha`/`--expected-size`, no private env).

## 0. Result in one paragraph

The freshly built unconditional default `xsa build` completed the full 100 GB
exact gate with **`rc=0`**, exact canonical output pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, size
**69,146,841,904 B**, and external **`cmp_rc=0`** against the certified
reference container. Plan (`d2c1b61d…`, 50,180 B), ranges and trailer
(`ad23d48b…`, 2,305,821,176 B) are **byte-identical to W76/W57/W47**, all 512
per-range `chi` files are **512/512 SHA-256 identical to W47 and W57**, all five
compact columns are **byte-identical to W69 and W76**, and 111/111 matched
canonical ranges verify/convert `BYTE_IDENTICAL`. GNU wall was
**3:05:01 (11,101 s; epoch delta 11,102 s)** vs W76 12,748 s (**0.8709x**,
-1,646 s), W69 13,517 s (**0.8213x**) and W57 15,773 s (**0.7039x**), and
**1.6806x the 6,606 s one-day budget** (W76 was 1.9298x). Range-fragment portion
**9,149.138 s = 0.8569x W76, 0.9324x W69, 1.3850x budget**; prep **1,952.862 s
= 0.9432x W76, 0.5272x W69, 0.2956x budget**. The gains are concentrated in the
newly merged lanes: **W79 Route** build **2,018.840 s vs W76 2,525.081 s
(0.7995x)** with root encode at `lanes=256, rung=128` (`root_encode_map=1`,
array bound 795,852,080 B), refine encode mapped with
`refine_encode_stage_out_peak=0` (W76 596,354,200 B), refine decode
444.886 s (0.8073x) and encode 917.273 s (0.6739x), at the honest cost of Route
build max RSS **335.90 GB vs W76 219.60 GB (+116.30 GB)**; **W80 View census
0.731 s vs W76 34.743 s (0.0210x)** and parse `root_workers=8` (`root_s`
174.081 → 44.376 s = 0.255x); **W81 Wires+Run 5,821.050 s vs W76 6,766.693 s
(0.8603x; 1.0120x W69)**, stream wall 5,685.199 s (0.8597x), tiles
**9,988,534 vs 51,843,401 (-80.7%)**, `lane_occupancy=1.000`, `expand_threads=256`.
Deterministic W70/W72/W73/W74/W75/W62 evidence is preserved exactly (v3
fragments 55.74 GB, compact carries 4.27 MB, list-transport fold with 0 spills,
W74 FdCache fan-in 64/depth 2, single order/one row expansion). Work disk
**101,008,097,026 B** (W76 101,008,097,212 B). W82 ran at far lower
shared-host load than W76 (load1 peak **273.42** vs W76 507.86), so Route/Wires
wall gains combine the merged code with lower contention; exact counters, hashes
and output are deterministic and independently checked. **W82 default full gate
PASS**; the one-day wall is still blocked at 1.6806x.

## 1. Fresh clean default build and identity

Clean worktree at `41ddabf5994c9d48b75cf64a0a17a3f5f033ea9b` (`git status
--porcelain` empty before build; receipt files were added only after identity
capture), isolated target `/tmp/w82-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w82-target-default \
  /usr/bin/time -v -o identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **4:48.69**
(user 516.29 s, sys 47.25 s, max RSS 3,590,724 KiB,
`identity/build-default.time.txt`, exit 0). Bundle:
`/tmp/w82-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-776try57/bundle`
(`identity/bundle-path.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=41ddabf5994c9d48b75cf64a0a17a3f5f033ea9b dirty=false source_sha256=c42b1571b45eab5f0f20d405b8d2a6e3512dbf40bc3a34e88d6c904fb7f14e44 bundle=5890da44b33f5ac8a59d1ed0844d2322bd11269be561b1daceb6d946848c4628` |
| binary SHA-256 | `5bf9aa28b27d7e65449558596b8402c3b6543342eb94f94f9c987b4a2447fdbc` |
| bundle SHA-256 (of MANIFEST) | `5890da44b33f5ac8a59d1ed0844d2322bd11269be561b1daceb6d946848c4628` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| chi tools | `chi_witness_chunks_test` `70fcb13e…`; `chi_chunks_selfcheck` `74b75ed9…` (byte-identical to W76) |
| chi selftest | `CHI_CHUNKS_SELFTEST_PASS roundtrips=770 determinism=136 queries=2400 refusals=24 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025 cursor_merges=7060 append_merges=6 append_determinism=4 fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4 synthetic512_windows=64` |
| W78 presence | `xsa token-build` and `xsa token-view --token-index` are present in the merged binary/tree (`xsa/Cargo.toml` adds `tokenizers = "=0.22.2"`); product SXI2 build path untouched, output byte-identical (`cmp_rc=0`) |

Every build and run used an `env -i` environment with no `XSA_BUILD_*`, no
`PFP_*` and no `ONE_EXPANSION_*` env. `source_sha256=c42b1571…` is the merged
W70-W81+W78 tree at `41ddabf5`.

## 2. Ordinary default full 100 GB command and monitoring

Exact wrapper (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w82/100g-default`:

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w82-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w82/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w82/100g-default/out/index
```

- No `--pfp`, no `--range-native-*`, no `--expected-sha`/`--expected-size`, no
  private env (asserted by `scripts/verify_w82.py` against `logs/command.sh`).
- Detached under `setsid nohup` with a 60 s process/load/free sampler
  (including prep child `pfp_parse`/`pfp_lift` comm/RSS), a 30 s
  `smaps_rollup` PSS sampler for `range_fragment`, and a waiter. 179 arm samples
  and 145 PSS samples were captured (`logs/samples.tsv`, `logs/pss-samples.tsv`).
  PID table: wrapper 2572027, `/usr/bin/time` 2572032, `xsa` 2572033, helper
  `range_fragment` 2609839 (fold/assemble child 3319347), samplers/waiter
  2572064/2572065/2572066 (`logs/pids-captured.txt`).
- Inputs: raw `/mnt/nvme2n1/erikg/pile-head100.txt` 100,000,000,000 B;
  map `/mnt/nvme2n1/erikg/pilemap100`; read-only canonical reference
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  (69,146,841,904 B, SHA-256 `312958d1…`; not modified).
- Start `2026-12-20T07:19:50Z` (epoch 1797751190) -> end
  `2026-12-20T10:24:52Z` (epoch 1797762292); waiter done
  `2026-12-20T10:24:55Z`.

## 3. Exact result

- `rc=0`, GNU time `Exit status: 0`; `logs/arm-time.txt`: wall **3:05:01
  (GNU 11,101 s; epoch delta 11,102 s)**, user 862,170.27 s + sys 32,932.59 s
  = **895,102.86 CPU-s (80.63 avg cores; GNU 8063%)**, max RSS
  **461,605,840 KiB (~440.4 GiB)**, sampled PSS peak **461,699,246 KiB**
  (anon 263,098,424; file 328,750,237), major/minor faults 116,751,513 /
  1,918,778,278; FS inputs/outputs 973,720,424 / 3,791,525,352.
- External `sha256sum`: `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (`logs/verify/index.sha256`); exact size 69,146,841,904 B
  (`logs/verify/index-size.txt`).
- **External `cmp_rc=0`** against the certified reference
  (`logs/verify/cmp-rc.txt`, empty `cmp.txt`, 18.70 s, `cmp-time.txt`); the
  reference SHA-256 is the same pin (`logs/verify/reference.sha256`).
- Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
  (50,180 B), ranges (`ranges.txt`, 58,852 B) and trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) are **byte-identical to W57** (and W47/W76).
- Per-range chi parity: all **512/512** per-range `chi` files are SHA-256
  identical to W47 and W57 (`logs/verify/matched-w47-byte-identical.txt`), and
  external `sha256sum` over all 512 files equals every `groups.ndjson` record
  (`files=512 unique=512 mismatches=0 bad=[]`).
- Columns: parse.u64 `0c8ee022…` (12,725,338,016 B), typemeta `6858f628…`
  (18,563,165,389 B), inverse `30ae91c2…` (12,725,338,016 B), histogram
  `d8bd9ad3…` (2,048 B), vocab `64bfd881…` (117,967,420,633 B) are
  **byte-identical to W69 and W76**.

## 4. Default geometry, policy and contract evidence

Raw lines are in `logs/stages.stderr`, `logs/errors.log`,
`logs/assemble.stderr`, `logs/fold.stderr`, `logs/features-w79-w81.txt`,
`logs/journal.json`, `logs/groups.ndjson`, `logs/contexts.txt`,
`logs/chunks.txt`, `logs/journal-checks.txt`, `logs/columns.txt`,
`logs/fragment-v3.txt`, `logs/carries.txt`.

- **Default geometry / capacity** (unchanged): `RANGE_NATIVE_PLAN_CAPACITY
  workers=256 descriptors=84966237833 grant=1073741824 slots=22105725
  requested_target=100000000 capacity_target=16579293 target=16579293
  action=clamp`; `RANGE_NATIVE_POOL lanes=256 slot_cap=22104849
  total_slot_capacity=5658841344 ... posting_extent=162447153728 posting_ram=0
  grant_per_lane=1073741824 workers=256`; `RANGE_NATIVE_CAPACITY
  slots=22104849 ... budget_bytes=1073741819 workers=256`.
- **Wide-lane / paged construction / lookahead**: `PFP_WIDE_LANE_POLICY
  version=1 mode=one_thread_per_lane lane_threads=1 pool_lanes=256 ...
  default_activation=ACTIVE`; `PFP_ROUTE_CONSTRUCTION phase=final magic=XRCONS01
  mode=wave bands_in=1404 bands_out=10171 team=256 pages_in=22
  pages_frontier=108 pages_out=159 page_bytes=1314816 cache_pages=6
  credit_bytes=7888896 window_credit_bytes=7888896
  work_credit_bytes=work_required_bytes=48090720 frontier_reserved=6898
  frontier_peak=737 wave_peak=737 bounded_floor_bytes=57083216
  lexical_order=1`; `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128
  generations=3 bin_cap=513 parents=1653 passes=1653 stops=475 open_windows=3
  gen_fallbacks=207 digit_fallbacks=1175 extra_decodes=475 max_children=257`;
  `PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256
  credit_budget_min=1017637968 credit_configured=1017637968
  credit_peak=1017195944 waves=210 max_wave=730 window=8 windows=471
  max_window=8 extent_reserve_peak=4992909080 extent_credit=0 splits=2315
  jobs=592640 log_events=32 fallback=0`.
- **Paged directory / shared immutable plan / one Route build**:
  `PFP_ROUTE_DIRECTORY phase=publish version=1 magic=XRPAGED1 bands=10171
  team=256 pages=159 page_bytes=1314816 file_bytes=209059840
  flat_metadata_bytes=208790288 digest=667bf1b005d9a256 lexical_order=1
  released_bytes=208790288`; `PFP_ROUTE_DIRECTORY phase=final bands=10171
  pages=159 page_bytes=1314816 plan_builds=1 plan_adopts=256 plan_jobs=10171
  plan_resident_bytes=0 plan_from_bands=1 digest=667bf1b005d9a256`;
  `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=10171
  resident_bytes=0 slots=22104849 scans=0 exact=0 decodes=84966237833
  publishes=1`; exactly one `RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=2018.839808
  cpu_s=194079.606463 maxrss_kib=335897404` and
  `RANGE_FRAG_ROUTE_PHASES view_s=164.007974 route_s=1849.746551
  root_census_s=9.545808 root_plan_s=0.433801 root_encode_s=437.472572
  refine_s=1388.337156 refine_decode_s=444.886234 refine_encode_s=917.273417
  refine_space_s=3.918918 planner_s=0.540042 prepare_s=0.540111
  engine_s=2014.294636 route_wall_s=2018.839808 route_cpu_s=194079.606463
  refine_parents=2315 refine_steps=11566 refine_splits=2315 refine_unary=0
  refine_keep=0 refine_write_offsets=173378553358 root_buckets=36590
  final_bands=10171 max_depth=555 refined_offsets=173378553358
  root_offsets=84966237833 posting_extent=162447153728
  posting_peak=162447153728 posting_ram=0 workers=256 grant=1073741824`;
  plan `RANGE_FRAG_PLAN n=100000000001 m=3181334488 jobs=10171 ranges=512
  requested=512 target=100000000` and `RANGE_FRAG_PLAN_PHASES plan_s=57.992030
  ... parallel_workers=256`.
- **W60 compact columns / dictionary census**: `logs/columns.txt`:
  `parse.u64` 12,725,338,016 B (`XSCIDS01 m=3181334488 k=2062573925 width=4`);
  `typemeta` 18,563,165,389 B (`XSCTYP01 k=2062573925 m=3181334488
  n=100000000000 terminal_id=862800296 freq_width=4 stride_width=5`);
  `inverse` 12,725,338,016 B (`XSCINV01 m=3181334488 width=4`); `vocab`
  117,967,420,633 B; `histogram` 2,048 B. Columns total **161,981,264,102 B**
  (all five byte-identical W69/W76). `PFP_VIEW_SCRATCH
  scratch_bytes=74363693677 stride_bytes=0 input_parse_bytes=12725338016
  input_vocab_bytes=117967420633` proves View reads the packed tape;
  `PFP_RADIX w=555 buckets=247681 ranges=10171 dictionary=2062573925
  census_bytes=625597046982 census_s=454.432042
  refined_offsets=173378553358 ... source=dictionary_typemeta
  root_offsets=84966237833 root_census_s=9.545808 census_unit=logical_key_bytes
  max_depth_used=555 multiword_buckets=0 target=16579293`.
- **W79 mapped Route encode + adaptive rung** (`PFP_ROUTE_OCCUPANCY`):
  `team=256 root_encode_lanes=256 root_encode_enc_type=128
  root_encode_cpu_s=9187.522255 root_encode_wall_s=437.472572
  root_encode_avg_cores=21.00 ... refine_decode_cpu_s=97756.276098
  refine_decode_wall_s=444.886234 refine_decode_avg_cores=219.73
  refine_encode_cpu_s=61969.776859 refine_encode_wall_s=917.273417
  refine_encode_avg_cores=67.56 refine_witness_s=4.070382
  refine_encode_batches=595 refine_encode_threads_min=110
  refine_waves_min=1 refine_waves_singletons=204 refine_encode_direct=0
  refine_decode_chunk_passes=2790 refine_decode_chunk_tasks=3211566
  refine_encode_stage_batches=595 refine_encode_stage_out_peak=0
  root_encode_map=1 refine_encode_map_batches=595
  refine_encode_map_out_peak=1532607312`. The adaptive rung fills the 256-lane
  team at rung 128 (`array bound 795,852,080 B` vs W76 `lanes=89 rung=512
  array bound 1,063,244,400 B`); all EF payload writes are mapped
  (`root_encode_map=1`, `refine_encode_map_batches=595`,
  `refine_encode_stage_out_peak=0`). Route write syscalls fell to
  `syscw=1371` (`wchar=924,404,769` B) vs W76's `wchar` tens of GB scale.
  Honest cost: Route build max RSS 335.90 GB vs W76 219.60 GB (+116.30 GB), the
  mapped root payload extent; overall GNU maxRSS (461.6 GB) is unchanged because
  the Wires+Run helper peak dominates.
- **W80 parallel View census + parse root-scatter cap**:
  `PFP_VIEW_PHASES ... census_s=0.730610 scatter_s=55.750728 plcp_s=90.813407
  rmq_s=1.866136 total_s=149.162011` (W76 census 34.742897 -> **0.0210x**);
  `PFP_PARSE ... scan_s=72.013351 root_s=44.376121 radix_s=52.606464
  gather_s=123.544808 name_s=76.197534 ... workers=32 root_workers=8` (W76
  root_s 174.081 -> 44.376 = **0.255x**; phase sum 445.635 -> 368.738);
  both `PFP_ID_PARSE` lines report `root_workers=8`.
- **W81 Wires+Run pipeline overhead**: `RANGE_FRAG_JOB_PIPELINE jobs=10171
  ranges=512 order_calls=10171 order_desc=84966237833
  expand_rows=100000000000 rows=100000000000 tiles=9988534
  order_s=250784.509702 grid_s=224010.187378 tile_plan_s=5673.970104
  expand_s=1223711.344528 sink_s=75993.633657 scan_wall_sum=57993.325872
  emit_wall_sum=85025.375991 pool_cap=5658841344
  peak_retained_slots=5629347805 boundary_probes=511
  boundary_desc=5050134714 phase_jobs=10171 phase_m11=490337464
  pipe_block_s=945313.761565 cat_wait_s=18.468286
  drain_wait_s=26170.195943 merge_s=9.181060`; `RANGE_FRAG_OVERLAP_PHASES
  schedule=lpt stream_wall_s=5685.198978 scan_wall_sum=57993.325872
  emit_wall_sum=85025.375991 lane_occupancy=1.000000 proc_cpu_s=615701.124294
  child_cpu_s=42395.172917 total_cpu_s=658096.297211 avg_cores=115.756071 ...
  overlap_s=5288.842466 emit_before_all_scans=501 pending_peak=38
  ready_queue_peak=22 credit_hits=0 scan_inflight_peak=256 ready_credit=256
  scan_window=256 job_pipeline=1 order_workers=256 expand_threads=256
  active_range_cap=16 pool_cap=5658841344 peak_retained_slots=5629347805`;
  `RANGE_FRAG_WIRES ranges=512 runs=31381597694 fresh=426 open=85
  wires_s=5800.999644 lane_prepare_s=0.064674 order_calls=10171
  order_desc=84966237833 expand_rows=0 order_s=250784.509702
  expand_s=0.000000`; `RANGE_FRAG_RUN ranges=512 lanes=256
  rows=100000000000 order_calls=0 order_desc=0 expand_rows=100000000000
  order_s=0.000000 expand_s=1223711.344528 wall_s=5685.198978`;
  `RANGE_FRAG_SESSION_PHASES plan_s=57.993559 wires_s=5821.050329
  run_s=0.000024 session_wall_s=7906.893567`. Tiles fell **51,843,401 ->
  9,988,534 (-80.7%)**, `tile_plan_s` 9,048.689 -> 5,673.970, and the expansion
  team scaled to 256 (`expand_threads=256` vs W76 128). `expand_s` rose to
  1,223,711 s wall-sum because it now includes `pipe_block_s=945,313.8` bounded
  producer backpressure; real throughput is the lower `stream_wall_s`
  (5,685.199 s vs W76 6,612.841 s = 0.8597x) and `lane_occupancy=1.000`.
- **W62 single-order pipeline / one expansion**: `RANGE_FRAG_OVERLAP
  ranges=512 lanes=256 scans=512 emits=512 rows=100000000000 order_calls=0
  order_desc=0 order_s=0.000000 expand_rows=100000000000
  order_pass_calls=10171 order_pass_desc=84966237833
  order_pass_s=250784.509702 job_pipeline=1`; `RANGE_FRAG_RETAIN
  retained_ranges=0 nonretained_ranges=512 replayed=0 replay_rows=0
  replay_order_calls=0`; all 512 `RANGE_FRAG_SCAN` lines `retained=0 overlap=1
  job_pipeline=1` (load sum 84,966,237,833, range 133,531,720..186,400,877),
  all 512 `RANGE_FRAG_RANGE` lines `overlap=1 job_pipeline=1 group_bytes=0`;
  `ONE_EXPANSION_GRID enabled=1 ranges=512 checked=512 fallback=0
  primary_wires=512 rows=100000000001 local_runs=31381597779
  closed_runs=31381597694 ownership=1 m11_samples_seed=490337464
  position_reads=0 cache_verify_mismatches=0 after_head=84966237833
  cert_ops=2589075429 cert_bytes=6362668980`;
  `ONE_EXPANSION_GRID_CERT ops=2589075429 after_head=2062573925
  bytes=6362668980 cpu_s=4430.113211`; `PFP_WIRES_RUN_CERT parallel=1
  threads=256 wall_s=27.625872 cpu_s=4430.113211 ops=2589075429
  after_head=2062573925 bytes=6362668980`; `PFP_WIRES_RUN_POLICY schedule=lpt
  lanes=256 ranges=512 ready_credit=256 scan_window=256 cert_threads=256
  stream=1 bounded_queue=1 default_activation=ACTIVE`.
- **W70 fragment v3 / m13 24-byte staging / m1 direct**:
  `logs/fragment-v3.txt` and independent 512-header read: all **512/512**
  fragments `XSBFRG01` version **3**, `fragment_bytes=55,738,673,421`,
  `block_count=30,646,602`, `m11_count=490,337,464`, `m12_count=30,646,092`,
  `m13_count=862,898,581`, `m13_stage_dir_bytes=3,145,728`. Assembly
  `BOUNDARY_CONCAT_PROFILE ... blocks=30646092 lanes=256 queue=1019
  m1_direct_blocks=30645581 m1_seam_511`; `BOUNDARY_ASSEMBLE_PROFILE
  payload_bytes=29247940928 directory_bytes=490337472 blocks=30646092
  m11=490337464 m12=30646092 m13=862898581 chi_raw=24185339204
  chi_distinct=24185339204 chi_overlaps=0 chi_runs=512`.
- **W72 compact carry ledger**: 512 `carries/carry.<g>` files only (8,336 B
  each, total **4,268,032 B**); no `carries/full.*`, no
  `full/range.*/chi-carry`, no `full/range.*/writer-carry`; `logs/groups.ndjson`
  has 512 records with only `basis_plan_sha256`, `basis_wires_sha256`, `chi`,
  `fragment`, `tail`, `writer_mode` (no `chi_carry`, no `group`); journal wires
  lists 512 carries and 512 local files; all 512 writer stderrs log
  `XSA_FINISH_ROW_CARRY out=.../full/range.<g>/scratch/writer-carry.tmp` and
  range scratch dirs are empty; `REPAIR_LEDGER where=wires mode=compact
  policy=compact-chi-only prefix_cap=4294967296 ranges=512 repairs=88726
  max_local=240 max_prefix=88726 prefix_sum=23092527 ledger_bytes=2851520
  local_slice_bytes=2839232 naive_prefix_bytes=738960864
  digest=889885cd75a7d976`.
- **W73 bounded tail-v2 fold**: `RANGE_FOLD_TRANSPORT tails=512 source=list
  argv_tail_paths=0 argv_bytes=329 credit_bytes=660152337408`; `BALANCED_FOLD
  shards=512 merges=511 rows=100000000001 acc_bytes=4252773328
  acc_sha256=534ad2831d929e519cdfbb8acbc49b52528c1f2f3ababc2269bfe7eeed1d5473
  workers_cap=16 workers_used=16 acc_heap_bytes=18916134208
  credit_bytes=660152337408 resident_peak_bytes=19318964328 spill_files=0
  spill_files_deleted=0 spill_bytes=0 spill_bytes_read=0 spill_peak_bytes=0`;
  `RANGE_FOLD tails=512 ... bytes=2305821176 contract=xsa-range-tail-v2
  credit_bytes=660152337408 workers_used=16 spill_files=0 ...`. No
  `fold.spill.*` or tail-list leftovers; `state/` empty; trailer byte-identical
  to W57.
- **W74 bounded chi-union**: `XSA_CHI_CHUNK_MERGE fragments=512 chunks=369287
  ranges=64 windows=32768 max_active=512 max_block_bytes=7680
  cursor_buffer_credit_bytes=503316480 budget_bytes=1006632960
  reader_files=512 reader_fds=64 fd_cache_max=64 fd_cache_opens=4159462
  fd_cache_evictions=4159398 fd_cache_hits=1806560 fanin_limit=64
  max_tree_fanin=64 max_tree_depth=2`; `XSA_CHI_UNION_EXTERNAL
  reason=auto_raw_exceeds_grant chunk_source=grant fragments=512 runs=512
  ranges=64 raw=24185339204 distinct=24185339204 duplicates=0
  chunk_values=7864320 generation_workers=1 generation_s=91.959323
  count_s=48.070345 encode_s=88.490703 peak_rss_kb=593284`;
  `XSA_CHI_UNION_SORTED ... min_range=372504954 max_range=381246208
  external=1`; `BOUNDARY_FULL_M5 fragments=512 raw=24185339204
  chi=24185339204 overlaps=0 bytes=12194502226 union=external_sorted`.
- **Contexts / journal / leftovers**: 512/512
  `full/range.<g>/context.stderr` contain one `SIDEBAND_TIME` and
  `text_at_calls=0`; `journal.format=xsa-range-fragment-v4`,
  `state=complete`, `ranges=512`, `writer_mode=chi-only`,
  `tail_contract=xsa-range-tail-v2`, `groups.count=512`; `groups.ndjson` 512
  records g=0..511 all `writer_mode=chi-only`, no `group` key, no `chi_carry`,
  basis plan SHA `d2c1b61d…`; zero files matching `rows.*`, `sideband.*`,
  `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`, `*.tmp`, `*.temp`,
  `*.tmp-range-fragment`, `.route-dir-*`, `fold.spill.*`; `state/` empty; all
  range scratch dirs empty; no `group` artifact; no scratch-root tmp.
  Compressed chunks: 369,287 chunks / 38,403,890,676 B (raw 193,482,713,632 B,
  saved 155,078,822,956 B / 80.15%); 512/512 `ONE_EXPANSION_WRITER`
  (`state_ok=1 carry_ok=1`) and 512/512 `ONE_EXPANSION_CHUNK_MERGE`; writer
  totals `events=31381597694 ordinary=24185279296 deferred=59905 finish=3
  total=24185339204`.
- **Chunk selfcheck / canonical parity**: `logs/verify/chunk-selfcheck.txt`
  `CHUNK_SELFCHECK_PASS ranges=512 raw=24185339204 unique=24185339204
  chunks=369287 bytes=38403890676` (rc 0). External chi file SHA check
  `files=512 unique=512 mismatches=0 bad=[]`; 512/512 SHA identical to W47 and
  W57. The plan equals W47/W57/W76, so 111/512 range boundaries match W37/M5;
  canonical `chi_witness_chunks_test verify` on all **111/111: `exact=1`**, and
  `convert` outputs **111/111 `BYTE_IDENTICAL`** to our chunk files
  (`logs/verify/chunk-verify-matched.txt`, `chunk-convert-matched.txt`, rc 0);
  global exactness is proven by `cmp_rc=0` and identical plan/ranges/trailer.

## 5. Phase timings and comparison vs W76 / W69 / W57 / one-day

All timings are from `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, GNU time and file mtimes (`logs/columns-timing.json`,
`metrics/metrics.json`).

### 5.1 W82 full default pipeline

| phase | W82 default | note |
|---|---:|---|
| GNU wall (07:19:50Z -> 10:24:52Z) | **11,102 s** (`3:05:01` GNU 11,101) | epoch delta 11,102 |
| CPU user + sys / avg cores | 895,102.86 s / **80.63** | GNU 8063% |
| **pre-helper parse/vocab/columns setup** | **1,952.862 s** | 32:33 |
| — parse columns (raw -> parse.u64/typemeta) | 483.576 s | W76 552.797 s (0.8748x); `root_workers=8` |
| — id-parse / lift / compact inverse | 650.510 s | W76 683.354 s (0.9519x); `PFP_LIFT_TIME 526.005 s` |
| — vocab (`PFP_VOCAB_BUCKETS`, groups=7) | 629.758 s | W76 630.921 s (0.9982x); `payload_spool=0` |
| — post-vocab column finalize / handoff | 189.019 s | W76 203.288 s (0.9298x) |
| **range-fragment portion (helper start -> end)** | **9,149.138 s** | 2:32:29; 0.8569x W76 |
| — helper run-native (`RANGE_NATIVE_SELF`) | 7,969.866 s | W76 9,405.828 s (0.8473x) |
| — View (`PFP_VIEW_PHASES`) | 149.162 s | **census 0.731** / scatter 55.751 / plcp 90.813 / rmq 1.866; scratch 74,363,693,677 B |
| — Route build (`builds=1`) | **2,018.840 s** | view 164.008 / route 1,849.747 / root_x 437.473 / refine 1,388.337 |
| — plan phase (`RANGE_FRAG_PLAN_PHASES`) | 57.992 s | jobs 10,171 / ranges 512 |
| — Wires+Run (W62 session wires phase) | **5,821.050 s** | stream wall 5,685.199; Wires line 5,800.999; Run line 5,685.199 |
| — session wall (`RANGE_FRAG_SESSION_PHASES`) | 7,906.894 s | route 2,018.840 + plan 57.994 + wires 5,821.050 + overhead |
| **post-helper tail** | **1,179.272 s** | 19:39 |
| — helper exit wait | 17.721 s | |
| — fold (`RANGE_FOLD tails=512`) | 289.574 s | trailer 2,305,821,176 B; list transport, 0 spills |
| — gap to assembly | 5.887 s | |
| — assemble (`RANGE_FRAG_ASSEMBLE_PHASES`) | **722.937 s** | m5/chi union; `SXI2_PASS`; W74 fan-in |
| — hash (assemble -> journal.json) | 47.904 s | |
| — group journal/checkpoint | 47.743 s | |
| — finish/cleanup | 47.506 s | |

### 5.2 Comparison (honest, shared-host observation)

| quantity | W82 default full 100 GB | W76 default full 100 GB | W69 default full 100 GB | W82/W76 | W82/W69 / note |
|---|---:|---:|---:|---:|---|
| full pipeline wall | **11,102 s** | 12,748 s | 13,517 s | **0.8709x (-1,646 s)** | **0.8213x (-2,415 s)**; vs 6,606 s budget **1.6806x** |
| CPU total / avg cores | 895,102.86 s / 80.63 | 961,112.21 s / 75.39 | 873,282.87 s / 64.61 | 0.9313x CPU | lower load, fewer CPU in Route encode |
| GNU max RSS / PSS peak | 461,605,840 / 461,699,246 KiB | 461,723,196 / 461,875,462 | 450,737,616 / 451,061,480 | 0.9997x / 0.9996x | total unchanged; Route build maxrss +116.3 GB (W79) |
| PSS anon / file peak | 263,098,424 / 328,750,237 KiB | 261,405,696 / 218,886,244 | 259,134,640 / 219,111,112 | +0.6% / +50.2% | file peak = W79 mapped root extent |
| pre-helper setup | **1,952.862 s** | 2,070.360 s | 3,704.474 s | **0.9432x (-117.5 s)** | 0.5272x W69; 0.2956x budget |
| — parse columns | 483.576 s | 552.797 s | 556.074 s | 0.8748x | W80 root scatter cap |
| — id-parse / lift / inverse | 650.510 s | 683.354 s | 1,492.152 s | 0.9519x | lift total 526.005 s (0.9720x W76) |
| — vocab | 629.758 s | 630.921 s | 1,462.070 s | 0.9982x | `payload_spool=0`, groups=7 |
| — post-vocab finalize | 189.019 s | 203.288 s | 194.178 s | 0.9298x | |
| range-fragment portion | **9,149.138 s** | 10,677.640 s | 9,812.526 s | **0.8569x (-1,528.5 s)** | 0.9324x W69; 1.3850x budget |
| helper run-native | 7,969.866 s | 9,405.828 s | 7,958.227 s | 0.8473x | 1.0015x W69 |
| View | 149.162 s | 209.445 s | 198.950 s | 0.7122x | **census 0.731 s vs 34.743 s (0.0210x)** |
| Route build | **2,018.840 s** | 2,525.081 s | 2,124.385 s | **0.7995x (-506.2 s)** | **0.9503x W69**; root 437.473 / refine 1,388.337 |
| plan phase | 57.992 s | 48.566 s | 44.804 s | 1.1941x | contended timing |
| Wires + Run (session wires) | **5,821.050 s** | 6,766.693 s | 5,752.096 s | **0.8603x (-945.6 s)** | **1.0120x W69**; 0.8812x budget |
| — overlap stream wall | 5,685.199 s | 6,612.841 s | 5,634.587 s | 0.8597x | 1.0090x W69 |
| fold | 289.574 s | 295.198 s | 275.344 s | 0.9809x | 1.0517x W69 |
| assembly | **722.937 s** | 811.659 s | 1,394.414 s | **0.8907x (-88.7 s)** | 0.5185x W69 |
| post-helper tail | 1,179.272 s | 1,271.812 s | 1,854.299 s | 0.9272x | 0.6360x W69 |
| work disk (`range-fragment`) | **101,008,097,026 B** | 101,008,097,212 B | 110,145,026,412 B | 1.0000x | 0.9170x W69 |
| output | 69,146,841,904 B | same | same | 1.000x | exact pin |
| fragments / columns | 55,738,673,421 / 161,981,264,102 B | same | columns same | 1.000x | byte-identical W76 |
| load1 sampled first/peak/last | 5.71 / **273.42** / 7.73 | 6.41 / 507.86 / 22.82 | 5.85 / 233.67 / 9.46 | | lower contention than W76 |

**Contention caveat (honest):** W82 ran at much lower shared-host load than W76:
sampled load1 first/peak/last **5.71 / 273.42 / 7.73** (W76 6.41 / 507.86 /
22.82). The peak is largely self-induced (256-thread helper). Route and
Wires+Run wall improvements therefore combine the merged W79/W81 code with the
lower contention and are **not** a controlled speedup measurement; exact
counters, hashes and the output are deterministic and independently checked.
W79 root encode wall rose 347.302 -> 437.473 s (1.2596x) while its CPU fell
25,067.8 -> 9,187.5 s (0.3665x, avg cores 72.18 -> 21.00): mapped payload writes
traded CPU/syscalls for page-cache/major-fault I/O, and the whole Route still
improved (0.7995x). W75 root census 5.370 -> 9.546 s (1.7776x) is a contended
timing observation, both far below W69's 39.024 s.

## 6. Disk and host

- Work disk at end (`work/range-fragment`): **101,008,097,026 B**:
  `full` 42,658,288,712 B (`chi` 38,403,890,676 B + tails + writer logs),
  `fragments` 55,738,673,421 B (v3), `wires` 299,545,120 B, `carries`
  4,268,032 B (512 x 8,336 B compact only), `trailer` 2,305,821,176 B,
  `logs` 600,102 B, `state` 0 B. Identical structure to W76 (work total -186 B,
  only log bytes).
- Output `out/index` **69,146,841,904 B** (hardlink to scratch/index); retained
  work + output **170,154,938,930 B**. Full scratch including ordinary column
  setup **332,136,216,421 B** (columns 161,981,264,102 B + work
  101,008,097,026 B + hardlinked index 69,146,841,904 B + directory
  accounting; W76 332,136,216,566 B).
- Host before arm: Mem available **837,724 MB** of 1,031,835 MB; free
  `/mnt/nvme1n1` 6,281,543,880,704 B, free `/mnt/nvme2n1` 5,195,935,117,312 B,
  load `5.71 6.85 19.88`. During arm: free `/mnt/nvme1n1` min sampled
  **5,782,771,273,728 B** -> after 5,949,393,379,328 B; free `/mnt/nvme2n1` min
  **5,195,913,994,240 B** -> after 5,195,913,867,264 B. After-arm load
  `7.63 9.47 14.79`; Mem available 825,535 MB; swap used 8,191 MB (full before
  and after, not touched by W82).

## 7. Differences vs W76, findings and regressions (reported, not hidden)

- **W79 mapped Route encode + adaptive rung (new)**: Route build 2,525.081 ->
  2,018.840 s (**0.7995x**, -506.2 s; 0.9503x W69). Root encode moved from
  `lanes=89 rung=512 array bound 1,063,244,400 B` to `lanes=256 rung=128 array
  bound 795,852,080 B` (`root_encode_map=1`, `refine_encode_map_batches=595`,
  `refine_encode_map_out_peak=1,532,607,312`, `refine_encode_stage_out_peak=0`
  vs W76 596,354,200). Refine decode 551.047 -> 444.886 s (0.8073x), refine
  encode 1,361.123 -> 917.273 s (0.6739x), witness 7.618 -> 4.070 s. Honest
  cost: Route build max RSS 219.60 -> 335.90 GB (+116.30 GB) and PSS file peak
  218.89 -> 328.75 GB (+109.86 GB), tracking the mapped root posting payload
  extent; overall GNU maxRSS (461.6 GB) and PSS peak (461.7 GB) are unchanged
  because the Wires+Run helper peak dominates. All plan/layout/posting/extent
  invariants identical (`posting_extent=162,447,153,728`,
  `refine_write_offsets=173,378,553,358`, `max_depth=555`, `final_bands=10,171`).
- **W80 parallel View census + parse root cap (new)**: View `census_s`
  34.743 -> **0.731 s (0.0210x)**, View total 209.445 -> 149.162 s (0.7122x);
  parse `root_workers=8`, `root_s` 174.081 -> 44.376 s (0.255x), parse phase sum
  445.635 -> 368.738 s (consistent with W80's 100 MB/1 GB/10 GB exact results).
  Column hashes unchanged.
- **W81 Wires+Run pipeline overhead (new)**: Wires+Run 6,766.693 -> 5,821.050 s
  (**0.8603x**, -945.6 s; 1.0120x W69); stream wall 6,612.841 -> 5,685.199 s
  (0.8597x); tiles 51,843,401 -> **9,988,534 (-80.7%)**; `tile_plan_s`
  9,048.689 -> 5,673.970; `lane_occupancy` 0.727 -> 1.000; `avg_cores`
  101.47 -> 115.76; `expand_threads` 128 -> 256; bounded pipe counters
  `pipe_block_s=945,313.762`, `drain_wait_s=26,170.196`, `cat_wait_s=18.468`,
  `merge_s=9.181`. Semantic counters (order once, Run order 0, one expansion,
  rows, grid/cert) remain exact and identical.
- **Retained W70-W75 wins preserved**: fragments v3 55,738,673,421 B with 512/512
  v3 and m13 24-byte staging, `m1_direct_blocks=30,645,581`/`m1_seam_blocks=511`;
  W72 compact carries only 4,268,032 B; W73 list-transport fold, 0 spills, exact
  trailer; W74 FdCache fan-in 64/depth 2, block 7,680 B, credit 503,316,480 B,
  assembly 722.937 s; W71 lift total 526.005 s (expand 87.867 s,
  `expand_team_sum=67`, `expand_lanes_max=32`, slab complete, 0 evictions);
  W75 vocab `payload_spool=0` (vocab 629.758 s) and root census 9.546 s.
- **W78 token-space prototype merged, product unchanged**: `xsa token-build` /
  `xsa token-view` exist and `tokenizers 0.22.2` compiles into the binary, but
  the product `xsa build` output is byte-identical (`cmp_rc=0`, same pin,
  plan/ranges/trailer/columns); no Tier1/Tier2/container mutation.
- **Post-helper tail** 1,271.812 -> 1,179.272 s (0.9272x), driven by assembly
  (-88.7 s) and fold/small tails.

## 8. What is NOT claimed / residual blockers

1. **One-day still blocked**: full ordinary default pipeline is **11,102 s =
   1.6806x the 6,606 s budget** (W76 1.9298x, W69 2.0462x, W57 2.3877x);
   range-fragment portion is **9,149.138 s = 1.3850x**, prep 1,952.862 s =
   0.2956x, and Wires+Run 5,821.050 s = 0.8812x budget. Route/Wires/lift floors
   remain and the one-day wall is still ~4.5 ks short.
2. **W79 Route RSS growth is real**: Route build max RSS rose +116.30 GB and
   PSS file peak +109.86 GB (mapped root posting payload extent), matching the
   W79 100 GB projection (+110-120 GB). It stays below the ~1 TB host and the
   overall process peak is unchanged here, but it is a host-memory residual risk.
3. **Timing deltas are contended, lower-load observations**: W82 ran at load1
   peak 273.42 vs W76 507.86. Route/Wires wall reductions are not a controlled
   speedup measurement; deterministic counters/hashes/output are exact.
4. **W79 root encode wall rose (347.3 -> 437.5 s) while CPU fell 2.7x**: mapped
   writes trade CPU for page-cache/major-fault I/O; the Route total still
   improved. Not attributed to a regression.
5. **W75 root census 5.370 -> 9.546 s**: contended timing observation, both far
   below W69's 39.024 s; parallel root census unchanged.
6. **Range-partition caveat**: 401/512 boundaries differ from W37/M5 (plan
   identical W57/W47/W76 `d2c1b61d…`); per-range canonical verify/convert applies
   exactly to the **111/111** matched ranges; all 512 pass standalone chunk
   selfcheck and are 512/512 SHA-identical to W47/W57, and global parity is
   proven by `cmp_rc=0` and identical plan/ranges/trailer.
7. **W78 prototype scope**: token-space index is independent of the product SXI2
   path; no A10/100 GB token run, emit/refresh-tier1 deferred; byte SXI2
   unchanged (no Tier1/Tier2/container mutation).
8. **Inherited blockers unchanged**: Pile working-disk/repair-cap and one-day
   wall remain tracked; no production/default/Lean/Emender/Tier2/
   Architecture-B/token-view changes were made here; no push/merge.

## 9. Verification, reproduce and artifacts

Run from the receipt root (or pass `--receipt .`):

```
python3 scripts/build_metrics.py
python3 scripts/collect_evidence.py
python3 scripts/verify_w82.py --arm /mnt/nvme1n1/erikg/w82/100g-default --receipt .
python3 scripts/verify_bundle.py \
  --root /tmp/w82-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-776try57/bundle \
  --expected 5890da44b33f5ac8a59d1ed0844d2322bd11269be561b1daceb6d946848c4628 --name default
# optional chunk re-verification: scripts/verify_chunks_w82.sh
```

`logs/verification.txt`:
`W82_DEFAULT_FULL_100G_GATE_PASS identity=git41ddabf5+dirtyfalse+bundle5890da44+bin5bf9aa28
command=ordinary_default_no_private_env_flags pin=312958d1f52a4793 size=69146841904
rc=0 cmp_rc=0 geometry=groups512/workers256/lanes256 slots22104849 target16579293
wide=ACTIVE pool=team256 lookahead=L128/G3/bin513 paged=1 shared_plan=1 route_builds=1
jobs=10171 bands_in=1404 frontier_reserved=6898 frontier_peak=737 route_wall_s=2018.840
w60=compact+dictionary_typemeta columns_identical_w69=1 columns_identical_w76=1
w68_lift_slab=complete1/evictions0/reloads0 w71_lift_expand=87.867s/expand_team_sum67/expand_lanes_max32
lift_total=526.005s w75_vocab=payload_spool0/vocab629.758s root_census=9.545808s
w79_route=root_map1/rung128/lanes256/refine_map595/stage_out0/threads_min110
w80_view=census0.731s/root_workers8 w81_pipe=tiles9988534/0.1927x_w76/expand_threads256
w62_order=once10171/run0/rows100000000000 job_pipeline=1
one_expansion=checked512/primary_wires512/fallback0/position_reads0 row_expansions=1
w70_fragment=v3_512/512_m13_24B m1_direct30645581/seam511 w72_carry=compact512/4268032B/no_duplicates
w73_fold=credit660152337408/workers16/spill0/list_transport
w74_fanin=fd_cache64/opens4159462/evictions4159398/hits1806560/block7680/credit503316480/depth2
chunks=369287/38403890676 raw=24185339204 contexts=512/512_text_at_calls0
journal=v4/chi-only/tail-v2/512_groups chunk_selfcheck=512/512
matched_verify=111/111 matched_convert=111/111 wall_full_s=11102 prep_s=1952.862
range_fragment_s=9149.138 wires_run_s=5821.050 vs_w76=0.8709x vs_w69=0.8213x
vs_w57=0.7039x vs_one_day=1.6806x maxrss_kib=461605840 pss_peak_kib=461699246
load_peak=273.42`.

- Identity: `identity/` (build log/time/cmd, version.json/txt, xsa.sha256,
  MANIFEST-build.sha256, bundle path/verify, guard, chi tools/selftest,
  git-head.txt, git-status-before.txt).
- Run/monitor logs: `logs/` (`command.sh`, arm-time/stdout/stderr/rc,
  start/end UTC+epoch, PIDs, sampler/pss scripts and TSV samples, waiter.log,
  load/mem/free/concurrent before/during/after snapshots, `stages.stderr`,
  `assemble.stderr`, `fold.stderr`, `journal.json`, `groups.ndjson`,
  `range-plan.txt`, `ranges.txt`, `errors.log`, `checkpoint.journal`,
  `columns.txt`, `columns-timing.json`, `fragment-v3.txt`, `carries.txt`,
  `contexts.txt`, `chunks.txt`, `journal-checks.txt`, `disk-usage.txt`,
  `features-w79-w81.txt`, `default-fast-stack-guard.log`, `verification.txt`).
- Verification artifacts: `logs/verify/` (`index.sha256`, `index-size.txt`,
  `reference.sha256`, `cmp-rc.txt`, `cmp.txt`, `sha-time.txt`, `cmp-time.txt`,
  `chunk-selfcheck.txt/.time.txt/.rc`, `chi-file-sha256.txt`,
  `chi-file-sha256-check.txt`, `matched-ranges.txt`,
  `matched-w47-byte-identical.txt`, `chunk-verify-matched.txt/.rc`,
  `chunk-convert-matched.txt/.rc`, `chi_witness_chunks_test`,
  `chi_chunks_selfcheck`, `verification.txt`).
- Scripts: `scripts/` (`verify_w82.py`, `verify_chunks_w82.sh`,
  `build_metrics.py`, `collect_evidence.py`, `verify_bundle.py`,
  `chi_witness_chunks_test`, `chi_chunks_selfcheck.cpp`,
  `chi_chunks_selfcheck.sha256`, `chi_witness_chunks_test.sha256`,
  `chi_chunks_selfcheck`).
- Metrics: `metrics/metrics.json`.
- Scratch preserved for inspection: `/mnt/nvme1n1/erikg/w82/100g-default`
  (scratch 332,136,216,421 B, output 69,146,841,904 B).
