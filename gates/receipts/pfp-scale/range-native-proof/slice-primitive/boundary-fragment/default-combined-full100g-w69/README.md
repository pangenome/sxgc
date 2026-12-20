# W69: fresh ordinary-default full 100 GB exact gate on merged main `5ee3889a`

Base: `main` `5ee3889aa16709a5395fc953be8257c353b06824` ("docs: record W68
compact-lift fix"), which merges W60 compact parse columns + dictionary root
census, W62 single-order job pipeline, W63 direct assembly (fragment v2) +
bounded chi/tail fan-in, W64 prep optimization, W65 Route occupancy, W67
Architecture-B token-view (unchanged token-view; no `xsa/src` change), and
W68 compact-lift page-slab fix. Isolated worktree only; **no production
edits**; receipt commit only; no push/merge; no Emender/Tier-2/Architecture-B
edits; no accepted artifact modified or deleted. The build is the **fresh
clean ordinary default** (no `XSA_BUILD_*`, no `PFP_*`, no
`ONE_EXPANSION_*`), and the run is the **ordinary default `xsa build` command
shape** (no `--pfp`, no internal `--range-native-*`, no `--expected-sha` /
`--expected-size`, no private env).

## 0. Result in one paragraph

The freshly built unconditional default `xsa build` completed the full
100 GB exact gate with **`rc=0`**, exact canonical output pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, size
**69,146,841,904 B**, and external **`cmp_rc=0`** against the certified
reference container. Plan (`d2c1b61d…`, 50,180 B), ranges and trailer
(`ad23d48b…`, 2,305,821,176 B) are **byte-identical to W57/W47**, and all 512
per-range `chi` files are **512/512 SHA-256 identical to W47 and W57**. The
W68 lift fix is confirmed at 100 GB: `slab_pages=6,213,544 == slab_pages_needed`,
`slab_complete=1`, `slab_evictions=0`, `slab_reloads=0`; lift finished all 3
waves in **1,348.138 s** with compact inverse `12,725,338,016 B` (W66 had 0
waves after 3,850 s and no output). W60 compact columns are exact
(`parse.u64` `XSCIDS01` 12,725,338,016 B, `typemeta` `XSCTYP01`
18,563,165,389 B, `inverse` `XSCINV01` 12,725,338,016 B; Route root census
`source=dictionary_typemeta`). W64 prep team ran with `workers=32` across
parse/id-parse/lift/vocab (`groups=6`): parse columns fell **1,108.18 ->
556.07 s (0.502x)** and post-vocab finalize **364.77 -> 194.18 s (0.532x)**,
but vocab measured **986.23 -> 1,462.07 s (1.483x slower)** and prep total was
**3,704.47 s vs W57 3,957.72 s (0.936x)** (W64's ~2.55 ks directional
projection did not hold on this shared-host arm). W65 Route build fell
**2,762.964 -> 2,124.385 s (0.769x)** (`refine_decode` 530.198 s vs 1,049.378,
avg cores 199.44 vs 116.63; `refine_encode` 933.409 s vs 1,102.234; witness
10.93 s vs 22.49; `direct=0`, chunk passes 2,790 / tasks 3,211,566, staged
batches 858). W62 single-order pipeline removed the duplicate order
(`order_calls` Wires+Run **20,342 -> 10,171**, `order_desc`
**169,932,475,666 -> 84,966,237,833**, Run order 0) and brought Wires+Run to
**5,752.096 s vs 7,616.153 s (0.755x)** with one row expansion
(`100,000,000,000`). W63 is active: **512/512 fragment v2**, bounded chi
fan-in (`fd_cache_max=64`, `max_tree_fanin=64`, `max_tree_depth=2`), tail-v2
fold `workers_cap=16`, fragment bytes **-4,167,864,352 B** exact, fold
**275.34 s vs 321.72 s (0.856x)**; however assembly measured **1,394.41 s vs
W57 853.31 s (1.634x)** because `XSA_CHI_UNION_EXTERNAL` count/encode rose
(see §7). GNU wall was **3:45:16 (13,517 s epoch; GNU 13,516 s)** vs W57
15,773 s (**0.8570x**, -2,256 s) and **2.0462x the 6,606 s one-day budget**;
range-fragment portion **9,812.526 s = 0.8305x W57, 1.4854x budget**. CPU
**873,282.87 s (806,565.95 user + 66,716.92 sys; 64.61 avg cores)**, GNU max
RSS **450,737,616 KiB (~429.9 GiB)**, sampled PSS peak **451,061,480 KiB**.
The host was shared and heavily loaded (load1 peak **233.67**, concurrent
W70/W71/W72 fleet lanes observed); timings are contended observations while
exact counts, hashes and the output are deterministic and independently
checked. **W69 default full gate PASS** (rc0 + exact pin/size + external cmp);
the W66 blocker is resolved.

## 1. Fresh clean default build and identity

Clean worktree at `5ee3889aa16709a5395fc953be8257c353b06824` (`git status
--porcelain` empty before build; receipt files were added only after identity
capture), isolated target `/tmp/w69-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w69-target-default \
  /usr/bin/time -v -o identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **4:36.10**
(user 421.61 s, sys 39.67 s, max RSS 3,396,724 KiB,
`identity/build-default.time.txt`, exit 0).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=5ee3889aa16709a5395fc953be8257c353b06824 dirty=false source_sha256=49a7e1afa50b2b454648ab79f0e4e5dbd2f4ed8154bcd6ff079efca5c00456bf bundle=8e44d46105a703dae00ed8ac67bc8fa85e2e4428235c72a2355126bec7afa95b` |
| binary SHA-256 | `fa37521c0be6024a00ae811faffaf2f1c57bedce78b036eb4af24ca6e8e5c3b7` |
| bundle SHA-256 (of MANIFEST) | `8e44d46105a703dae00ed8ac67bc8fa85e2e4428235c72a2355126bec7afa95b` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| chi tools | `chi_witness_chunks_test` `a0bb2b9e…`; `chi_chunks_selfcheck` `d221b561…` (unchanged from W66/W63 header) |
| chi selftest | `CHI_CHUNKS_SELFTEST_PASS roundtrips=258 determinism=136 queries=2400 refusals=24 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025 cursor_merges=7060 append_merges=6 append_determinism=4 fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4` |

`source_sha256=49a7e1af…` is unchanged from W68 (W67/W68 merged only docs/tests
beyond the same source tree; the W67 Architecture-B token-view is unchanged and
no Emender/Tier-2/Architecture-B file was touched). Every build and run used an
`env -i` environment with no `XSA_BUILD_*`, no `PFP_*` and no
`ONE_EXPANSION_*` env.

## 2. Ordinary default full 100 GB command and monitoring

Exact wrapper (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w69/100g-default`:

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w69-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w69/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w69/100g-default/out/index
```

- No `--pfp`, no `--range-native-*`, no `--expected-sha`/`--expected-size`, no
  private env (asserted by `scripts/verify_w69.py` against `logs/command.sh`).
- Detached under `setsid nohup` with a 60 s process/load/free sampler
  (including prep child `pfp_parse`/`pfp_lift` comm/RSS), a 30 s
  `smaps_rollup` PSS sampler for `range_fragment`, and a waiter. 222 arm
  samples and 203 PSS samples were captured (`logs/samples.tsv`,
  `logs/pss-samples.tsv`). PID table: wrapper/setsid 1420004,
  `/usr/bin/time` 1420009, `xsa` 1420010, helper `range_fragment` 1505491
  (later fold 1926909, assemble 1932408), samplers/waiter 1420059/1420060/1420061.
- Inputs: raw `/mnt/nvme2n1/erikg/pile-head100.txt` 100,000,000,000 B;
  map `/mnt/nvme2n1/erikg/pilemap100`; read-only canonical reference
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  (69,146,841,904 B, SHA-256 `312958d1…`; not modified).
- Start `2026-12-19T21:43:04Z` (epoch 1797716584) -> end
  `2026-12-20T01:28:21Z` (epoch 1797730101); waiter done
  `2026-12-20T01:28:40Z`.

## 3. Exact result

- `rc=0`, GNU time `Exit status: 0`; `logs/arm-time.txt`: wall **3:45:16
  (GNU 13,516 s; epoch delta 13,517 s)**, user 806,565.95 s + sys 66,716.92 s
  = **873,282.87 CPU-s (64.61 avg cores; GNU 6460%)**, max RSS
  **450,737,616 KiB (~429.9 GiB)**, major/minor faults 112,350,293 /
  2,608,587,324; FS inputs/outputs 1,734,531,928 / 3,913,951,776 blocks.
- External `sha256sum`: `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (`logs/verify/index.sha256`); exact size 69,146,841,904 B
  (`logs/verify/index-size.txt`).
- **External `cmp_rc=0`** against the certified reference
  (`logs/verify/cmp-rc.txt`, empty `cmp.txt`, 21.51 s, `cmp-time.txt`); the
  reference SHA-256 is the same pin (`logs/verify/reference.sha256`).
- Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
  (50,180 B), ranges (`ranges.txt`, 58,852 B) and trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) are **byte-identical to W57** (and W47).
- Per-range chi parity: all **512/512** per-range `chi` files are SHA-256
  identical to W47 and W57 (`logs/verify/matched-w47-byte-identical.txt`),
  and external `sha256sum` over all 512 files equals every `groups.ndjson`
  record (`files=512 unique=512 mismatches=0 bad=[]`).

## 4. Default geometry, policy and contract evidence

Raw lines are in `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, `logs/journal.json`, `logs/groups.ndjson`,
`logs/contexts.txt`, `logs/chunks.txt`, `logs/journal-checks.txt`.

- **Default geometry / capacity** (unchanged): `RANGE_NATIVE_PLAN_CAPACITY
  workers=256 descriptors=84966237833 grant=1073741824 slots=22105725
  requested_target=100000000 capacity_target=16579293 target=16579293
  action=clamp`; `RANGE_NATIVE_POOL lanes=256 slot_cap=22104849
  total_slot_capacity=5658841344 ... posting_extent=162447153728 posting_ram=0
  grant_per_lane=1073741824 workers=256`; `RANGE_NATIVE_CAPACITY
  slots=22104849 ... budget_bytes=1073741819 workers=256`.
- **Wide-lane / paged construction / lookahead**: `PFP_WIDE_LANE_POLICY
  version=1 mode=one_thread_per_lane pool_lanes=256
  construction_credit=adaptive_root_team parallel_route_pool=team_unless_explicit_cap
  default_activation=ACTIVE`; `PFP_ROUTE_CONSTRUCTION phase=final magic=XRCONS01
  mode=wave bands_in=1404 bands_out=10171 team=256 pages_in=22
  pages_frontier=108 pages_out=159 page_bytes=1314816 cache_pages=6
  credit_bytes=7888896 work_credit_bytes=work_required_bytes=48090720
  frontier_reserved=6898 frontier_peak=737 wave_peak=737
  bounded_floor_bytes=57083216 lexical_order=1`; `PFP_ROUTE_LOOKAHEAD
  mode=first_divergence L=128 generations=3 bin_cap=513 parents=1653
  passes=1653 stops=475 open_windows=3 gen_fallbacks=207 digit_fallbacks=1175
  extra_decodes=475 max_children=257`; `PFP_ROUTE_PARALLEL mode=lookahead
  team=256 pool=256 credit_budget_min=1017637968 credit_configured=1017637968
  credit_peak=1016788208 waves=210 max_wave=730 window=8 windows=471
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
  publishes=1`; exactly one `RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=2124.385308
  cpu_s=222265.362957 maxrss_kib=220713196` and
  `RANGE_FRAG_ROUTE_PHASES view_s=203.821076 route_s=1920.055877
  root_census_s=39.023892 root_plan_s=0.361895 root_encode_s=391.532981
  refine_s=1484.732200 refine_decode_s=530.197861 refine_encode_s=933.409238
  refine_space_s=4.318354 refine_parents=2315 refine_steps=11566
  refine_splits=2315 refine_write_offsets=173378553358 root_buckets=36590
  final_bands=10171 max_depth=555 refined_offsets=173378553358
  root_offsets=84966237833 posting_extent=162447153728 posting_peak=162447153728
  posting_ram=0 workers=256`; plan `RANGE_FRAG_PLAN n=100000000001
  m=3181334488 jobs=10171 ranges=512 requested=512 target=100000000` and
  `RANGE_FRAG_PLAN_PHASES plan_s=44.804179 ... parallel_workers=256`.
- **W60 compact columns / dictionary census**: `logs/columns.txt`:
  `parse.u64` 12,725,338,016 B (`XSCIDS01 m=3181334488 k=2062573925 width=4`,
  W57 u64 25,450,675,904 B, **0.500x**); `typemeta` 18,563,165,389 B
  (`XSCTYP01 k=2062573925 m=3181334488 n=100000000000 terminal_id=862800296
  freq_width=4 stride_width=5`, W57 `phrases.ref` 49,501,774,200 B,
  **0.375x**); `inverse` 12,725,338,016 B (`XSCINV01 m=3181334488 width=4`,
  **0.500x**); `vocab` 117,967,420,633 B and `histogram` 2,048 B unchanged.
  Columns total **161,981,264,102 B** vs W57 218,370,548,689 B (0.7418x).
  `PFP_VIEW_SCRATCH scratch_bytes=74363693677 stride_bytes=0
  input_parse_bytes=12725338016 input_vocab_bytes=117967420633` proves View
  reads the packed tape; `PFP_RADIX w=555 buckets=247681 ranges=10171
  dictionary=2062573925 census_bytes=625597046982 census_s=569.221754
  refined_offsets=173378553358 census_posting_bytes=348821989184
  posting_extent=162447153728 posting_peak=162447153728 source=dictionary_typemeta
  root_offsets=84966237833 root_census_s=39.023892 census_unit=logical_key_bytes
  max_depth_used=555 multiword_buckets=0 target=16579293`.
- **W68 compact-lift slab fix**: `PFP_LIFT lower=3181334488 upper=102360138
  words=98154385 ranges=67 slots=3074358816 counted=routed=ordered=3074358816
  shared_groups=16270772 ranks=3181334488 posting_bytes=49189741056
  array_bound=116005505584 lower_resident_bytes=12725338016
  slab_pages=6213544 slab_pages_needed=6213544 slab_complete=1
  slab_evictions=0 slab_reloads=0`; `XSA_SHAPE site=lift choice=resident
  footprint=25450675904 grant=660399897600 reason=footprint_fits_grant
  margin=455673277440 sequential_footprint=12932619888 inverse_bytes=12725338016
  sink_arrays=207281872`; `PFP_LIFT_TIME view=11.387 count=59.657 plan=0.000
  route=189.622 sort=151.788 expand=905.934 finish=29.750 total=1348.138
  waves=3 team_sum=96 ranges=67 slots=3074358816 extent=3074358816
  workers=32`. (W57: total 1307.386, sort 324.454, expand 738.855, 4 workers,
  3 waves; W66 aborted after 3,850 s with 0 waves, 499.2 GB wchar, 845.4 GB
  write_bytes and no output.)
- **W64 prep workers**: `PFP_PARSE ... workers=32` (phase sum 455.904 s, vs
  W57 1,020.354 phase sum), two `PFP_ID_PARSE ... workers=32` (phase sums
  12.060/0.204 s), `PFP_LIFT_TIME ... workers=32`, `PFP_VOCAB_BUCKETS
  k=2062573925 bytes=117967420633 source_ranges=6 target_ranges=1
  source_pages=23775499 source_bytes=97384441856 fragments=2062573925
  request_spool=49501774200 payload_spool=134468012025 block=1048576
  workers=32 groups=6`.
- **W65 Route occupancy/work**: `PFP_ROUTE_OCCUPANCY team=256
  root_encode_lanes=89 root_encode_enc_type=512 root_encode_cpu_s=24432.953773
  root_encode_wall_s=391.532981 root_encode_avg_cores=62.40
  refine_decode_cpu_s=105740.187528 refine_decode_wall_s=530.197861
  refine_decode_avg_cores=199.44 refine_encode_cpu_s=70319.029193
  refine_encode_wall_s=933.409238 refine_encode_avg_cores=75.34
  refine_witness_s=10.928105 refine_witness_cpu_s=1005.997464
  refine_encode_batches=858 refine_encode_threads_min=34
  refine_waves_min=1 refine_waves_singletons=204 refine_encode_direct=0
  refine_decode_chunk_passes=2790 refine_decode_chunk_tasks=3211566
  refine_encode_stage_batches=858 refine_encode_stage_out_peak=596354200`.
  (W57: Route 2,762.964 s; decode 1,049.378 s at 116.63 avg cores; encode
  1,102.234 s at 117.26 avg cores; witness 22.494 s; batches 595;
  threads_min 6.)
- **W62 single-order pipeline / one expansion**: `RANGE_FRAG_JOB_PIPELINE
  jobs=10171 ranges=512 order_calls=10171 order_desc=84966237833
  expand_rows=100000000000 rows=100000000000 tiles=51843401 order_s=208379.586979
  grid_s=190273.251037 tile_plan_s=7211.316977 expand_s=619771.092897
  sink_s=78341.787268 scan_wall_sum=48963.082567 emit_wall_sum=86211.233332
  pool_cap=5658841344 peak_retained_slots=5641290735 boundary_probes=511
  boundary_desc=5050134714 phase_jobs=10171 phase_m11=490337464`;
  `RANGE_FRAG_JOB_BOUNDARY ranges=512 probes=511 descriptors=5050134714
  wall_s=36.570638`; `RANGE_FRAG_OVERLAP ranges=512 lanes=256 scans=512
  emits=512 rows=100000000000 order_calls=0 order_desc=0
  expand_rows=100000000000 order_s=0.000000 expand_s=619771.092897
  order_pass_calls=10171 order_pass_desc=84966237833
  order_pass_s=208379.586979 job_pipeline=1`; `RANGE_FRAG_OVERLAP_PHASES
  schedule=lpt stream_wall_s=5634.587430 scan_wall_sum=48963.082567
  emit_wall_sum=86211.233332 lane_occupancy=0.711035
  total_cpu_s=588565.420151 avg_cores=104.455815 first_emit_start_s=97.253890
  last_scan_end_s=5416.943332 last_emit_end_s=5631.160180
  overlap_s=5319.689441 emit_before_all_scans=499 pending_peak=39
  ready_queue_peak=23 credit_hits=0 scan_inflight_peak=256 ready_credit=256
  scan_window=256 job_pipeline=1 order_workers=256 expand_threads=128
  active_range_cap=16 pool_cap=5658841344 peak_retained_slots=5641290735`;
  `RANGE_FRAG_WIRES ranges=512 runs=31381597694 fresh=426 open=85
  wires_s=5722.360393 lane_prepare_s=0.066438 order_calls=10171
  order_desc=84966237833 expand_rows=0 order_s=208379.586979
  expand_s=0.000000`; `RANGE_FRAG_RUN ranges=512 lanes=256
  rows=100000000000 order_calls=0 order_desc=0 expand_rows=100000000000
  order_s=0.000000 expand_s=619771.092897 wall_s=5634.587430`;
  `RANGE_FRAG_RETAIN retained_ranges=0 nonretained_ranges=512 replayed=0
  replay_rows=0 replay_order_calls=0`; all 512 `RANGE_FRAG_SCAN` lines
  `retained=0 overlap=1 job_pipeline=1` (load sum 84,966,237,833, range
  133,531,720..186,400,877), all 512 `RANGE_FRAG_RANGE` lines `overlap=1
  job_pipeline=1`; `ONE_EXPANSION_GRID enabled=1 ranges=512 checked=512
  fallback=0 primary_wires=512 rows=100000000001 local_runs=31381597779
  closed_runs=31381597694 ownership=1 m11_samples_seed=490337464
  position_reads=0 cache_verify_mismatches=0 after_head=84966237833
  cert_ops=2589075429 cert_bytes=6362668980`; `PFP_WIRES_RUN_CERT parallel=1
  threads=256 wall_s=21.960777 cpu_s=3547.151938 ops=2589075429
  bytes=6362668980`; `PFP_WIRES_RUN_POLICY schedule=lpt lanes=256 ranges=512
  ready_credit=256 scan_window=256 cert_threads=256 stream=1 bounded_queue=1
  default_activation=ACTIVE`; `RANGE_FRAG_SESSION_PHASES plan_s=44.806377
  wires_s=5752.096042 run_s=0.000033 session_wall_s=7924.914041`.
- **W63 fragment v2 / bounded fan-in / tail-v2 fold**: `logs/fragment-v2.txt`
  and independent header read: all **512/512** fragments `XSBFRG01` version
  **2**, `fragment_bytes=62,638,716,341` (W57 66,806,580,693; delta
  **-4,167,864,352 = 490,337,464×8 + 30,646,092×8 − 512×8**),
  `block_count=30,646,602`, `m11_count=490,337,464`, `m12_count=30,646,092`,
  `m13_count=862,898,581`. `XSA_CHI_CHUNK_MERGE fragments=512 chunks=369287
  ranges=64 windows=32768 max_active=512 max_block_bytes=3840
  cursor_buffer_credit_bytes=251658240 budget_bytes=1006632960
  reader_files=512 reader_fds=64 fd_cache_max=64 fanin_limit=64
  max_tree_fanin=64 max_tree_depth=2`; `BALANCED_FOLD shards=512 merges=511
  rows=100000000001 acc_bytes=4252773328
  acc_sha256=534ad2831d929e519cdfbb8acbc49b52528c1f2f3ababc2269bfe7eeed1d5473
  workers_cap=16`; `RANGE_FOLD tails=512 ... bytes=2305821176
  contract=xsa-range-tail-v2`. Assembly profile:
  `ingest_s=579.893237 ... chi_generate_s=95.441753 chi_count_s=382.221935
  chi_encode_s=283.461420 m11_s=8.116354 m12_s=0.570345 m13_entries_s=39.921891
  payload_bytes=29247940928 blocks=30646092 m11=490337464 m12=30646092
  m13=862898581 chi_raw=24185339204 chi_distinct=24185339204 chi_overlaps=0
  chi_runs=512`; `SXI2_PASS bytes=69146841904 lite=1 members=10`.
- **Contexts / journal / leftovers**: 512/512
  `full/range.<g>/context.stderr` contain one `SIDEBAND_TIME` and
  `text_at_calls=0`; `journal.format=xsa-range-fragment-v4`,
  `state=complete`, `ranges=512`, `writer_mode=chi-only`,
  `tail_contract=xsa-range-tail-v2`, `groups.count=512`; `groups.ndjson` 512
  records g=0..511 all `writer_mode=chi-only`, no `group` key, basis plan SHA
  `d2c1b61d…`; zero files matching `rows.*`, `sideband.*`, `*.transport`,
  `*.runs`, `*.chi-*`, `*.merge-tmp`, `*.tmp`, `*.temp`,
  `*.tmp-range-fragment`, `.route-dir-*`; `state/` empty; all range scratch
  dirs empty; no `group` artifact; no scratch-root tmp. Compressed chunks:
  369,287 chunks / 38,403,890,676 B (raw 193,482,713,632 B, saved
  155,078,822,956 B / 80.15%); 512/512 `ONE_EXPANSION_WRITER`
  (`state_ok=1 carry_ok=1`) and 512/512 `ONE_EXPANSION_CHUNK_MERGE`; writer
  totals `events=31381597694 ordinary=24185279296 deferred=59905 finish=3
  total=24185339204`.
- **Chunk selfcheck / canonical parity**: `logs/verify/chunk-selfcheck.txt`
  `CHUNK_SELFCHECK_PASS ranges=512 raw=24185339204 unique=24185339204
  chunks=369287 bytes=38403890676` (rc 0, 12:21.83). External chi file SHA
  check `files=512 unique=512 mismatches=0 bad=[]`; 512/512 SHA identical to
  W47 and W57. The plan equals W47/W57, so 111/512 range boundaries match
  W37/M5; canonical `chi_witness_chunks_test verify` on all **111/111:
  `exact=1`**, and `convert` outputs **111/111 `BYTE_IDENTICAL`** to our chunk
  files (`logs/verify/chunk-verify-matched.txt`, `chunk-convert-matched.txt`,
  rc 0); global exactness is proven by `cmp_rc=0` and identical
  plan/ranges/trailer.

## 5. Phase timings and comparison vs W57 / W66 / one-day

All timings are from `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, GNU time and file mtimes (`logs/columns-timing.json`).

### 5.1 W69 full default pipeline

| phase | W69 default | note |
|---|---:|---|
| GNU wall (start 21:43:04Z -> end 01:28:21Z) | **13,517 s** (`3:45:16`) | epoch delta; GNU 13,516 s |
| CPU user + sys / avg cores | 873,282.87 s / **64.61** | GNU 6460%; contended |
| **pre-helper parse/vocab/columns setup** | **3,704.474 s** | 1:01:44 |
| — parse columns (raw -> parse.u64/typemeta) | 556.074 s | W57 1,108.18 s (0.502x) |
| — id-parse / lift / compact inverse | 1,492.152 s | W57 1,498.54 s; `PFP_LIFT_TIME 1,348.138 s` |
| — vocab (`PFP_VOCAB_BUCKETS`, groups=6) | 1,462.070 s | W57 986.23 s (1.483x slower) |
| — post-vocab column finalize / handoff | 194.178 s | W57 364.77 s (0.532x) |
| **range-fragment portion (helper start -> end)** | **9,812.526 s** | 2:43:33; 0.8305x W57 |
| — helper run-native (`RANGE_NATIVE_SELF`) | 7,958.227 s | W57 10,456.826 s |
| — View (`PFP_VIEW_PHASES`) | 198.950 s | census 38.830 / scatter 54.325 / plcp 103.595 / rmq 2.198; scratch 74,363,693,677 B |
| — Route build (`builds=1`) | **2,124.385 s** | view 203.821 / route 1,920.056 / root_x 391.533 / refine 1,484.732 |
| — plan phase (`RANGE_FRAG_PLAN_PHASES`) | 44.804 s | jobs 10,171 / ranges 512 |
| — Wires+Run (W62 session wires phase) | **5,752.096 s** | stream wall 5,634.587; Wires line 5,722.360; Run line 5,634.587 |
| — session wall (`RANGE_FRAG_SESSION_PHASES`) | 7,924.914 s | route 2,124.385 + plan 44.806 + wires 5,752.096 + overhead |
| **post-helper tail** | **1,854.299 s** | 30:54 |
| — helper exit wait | 21.574 s | |
| — fold (`RANGE_FOLD tails=512`) | 275.344 s | trailer 2,305,821,176 B |
| — gap to assembly | 4.910 s | |
| — assemble (`RANGE_FRAG_ASSEMBLE_PHASES`) | **1,394.414 s** | m5 union; `SXI2_PASS`; W63 fan-in |
| — hash (assemble -> journal.json) | 53.445 s | |
| — group journal/checkpoint | 52.328 s | |
| — finish/cleanup | 52.284 s | |

### 5.2 Comparison (honest, shared-host observation)

| quantity | W69 default full 100 GB | W57 default full 100 GB | ratio / note |
|---|---:|---:|---|
| full pipeline wall | **13,517 s** | 15,773 s | **0.8570x (-2,256 s)**; vs 6,606 s budget **2.0462x** |
| pre-helper setup | **3,704.474 s** | 3,957.72 s | 0.9360x (-253.25 s); 0.5608x budget |
| range-fragment portion | **9,812.526 s** | 11,815.28 s | **0.8305x (-2,002.75 s)**; 1.4854x budget |
| helper run-native | 7,958.227 s | 10,456.826 s | 0.7611x |
| View | 198.950 s | 198.971 s | 1.000x |
| Route build | **2,124.385 s** | 2,762.964 s | **0.7689x (-638.58 s)** |
| — refine decode | **530.198 s** | 1,049.378 s | **0.5052x** (avg cores 199.44 vs 116.63) |
| — refine encode | 933.409 s | 1,102.234 s | 0.8468x (avg cores 75.34 vs 117.26) |
| — refine witness | 10.928 s | 22.494 s | 0.4858x (serial) |
| plan phase | 44.804 s | 40.785 s | 1.0985x (contended) |
| Wires + Run (session wires) | **5,752.096 s** | 7,616.153 s | **0.7552x (-1,864.06 s)** |
| — overlap stream wall | 5,634.587 s | 7,536.243 s | 0.7476x |
| fold | 275.344 s | 321.72 s | 0.8559x |
| assembly | **1,394.414 s** | 853.31 s | **1.6341x (+541.10 s) — W63 fan-in regression** |
| post-helper tail | 1,854.299 s | 1,358.45 s | 1.3651x |
| CPU total / avg cores | 873,282.87 s / 64.61 | 1,589,287.89 s / 100.76 | contended |
| GNU max RSS / PSS peak | 450,737,616 / 451,061,480 KiB | 458,183,784 / 458,146,908 KiB | 0.9837x / 0.9845x |
| PSS anon / file peak | 259,134,640 / 219,111,112 KiB | 261,094,428 / 213,410,818 KiB | file peak +2.7% |
| load1 sampled first/peak/last | 5.85 / **233.67** / 9.46 | 8.05 / 379.14 / 12.84 | shared host contention |
| work disk (`range-fragment`) / output | 110,145,026,412 / 69,146,841,904 B | 114,312,879,793 / 69,146,841,904 B | -4,167,853,381 B work |
| fragments / columns | 62,638,716,341 / 161,981,264,102 B | 66,806,580,693 / 218,370,548,689 B | -4,167,864,352 / -56,389,284,587 B |
| retained work + output | 179,291,868,316 B | 183,459,721,697 B | -4,167,853,381 B |

W66 blocker comparison: W66 was aborted at 5,111 s with `pfp_lift` at 3,850 s
and **0/3 waves**, 499,219,864,924 B logical wchar, 845,403,656,192 B physical
write_bytes, ~96.2 GiB RSS, no output. W69 prep completed in 3,704.474 s
(0.725x the W66 abort arm), lift finished 3/3 waves in 1,348.138 s with a
complete slab and zero evictions/reloads, and produced the exact
69,146,841,904 B output (`cmp_rc=0`).

**Contention caveat (honest):** the host was shared by other fleet lanes
throughout: load1 first/peak/last 5.85/233.67/9.46, with 118–233 during
Route/pipeline; a `ps` snapshot at `2026-12-19T23:16Z`
(`logs/concurrent-during-arm-2316.txt`) captured W70 and W71 `g++` builds of
`range_fragment.cpp`, W72 `/tmp/w72-range_fragment_base.py ... 1g-base`,
`xsa token-view`, and node workers. Wall/CPU deltas are therefore contended
observations, not controlled speedups; exactness, counters and hashes are
deterministic and independently checked. The prep vocab measurement (1,462 s
vs W57 986 s) and the assembly regression occurred under this same contention.

## 6. Disk and host

- Work disk at end (`work/range-fragment`): **110,145,026,412 B**:
  `full` 44,150,317,308 B (chunk `chi` 38,403,890,676 B + tails + carries +
  writer logs), `fragments` 62,638,716,341 B, `wires` 299,545,120 B,
  `carries` 748,864,288 B, `trailer` 2,305,821,176 B, `logs` 599,092 B,
  `state` 0 B.
- Output `out/index` **69,146,841,904 B** (hardlink to scratch/index); retained
  work + output **179,291,868,316 B**. Full scratch including ordinary column
  setup **341,273,145,655 B** (columns 161,981,264,102 B + work
  110,145,026,412 B + hardlinked index 69,146,841,904 B + directory
  accounting).
- Host before arm: Mem available ~816 GiB of 1,007 GiB; free `/mnt/nvme1n1`
  7,019,992,367,104 B, free `/mnt/nvme2n1` 5,201,313,058,816 B, load
  `5.84 6.98 8.35` (shared host). Free `/mnt/nvme1n1` min sampled
  6,496,915,021,824 B -> after 6,663,436,623,872 B; free `/mnt/nvme2n1` min
  5,195,007,180,800 B -> after 5,195,963,228,160 B (View scratch removed;
  read-only references only). After-arm load `5.49 6.32 12.31`.

## 7. Differences vs W57, findings and regressions (reported, not hidden)

- **W60 compact columns exact**: parse/inverse halve and typemeta is 0.375x
  of `phrases.ref`; all column sizes match W66's preserved partial columns
  (`parse.u64` 12,725,338,016, `typemeta` 18,563,165,389); View reads packed
  input (`input_parse_bytes=12,725,338,016`, `stride_bytes=0`); Route root
  census `source=dictionary_typemeta` (`root_census_s=39.024` vs W57
  `rank_view_heads` 15.276, +23.75 s, offset by refine savings).
- **W68 lift fixed**: complete slab `6,213,544` IdPages, zero
  evictions/reloads, 3/3 waves in 1,348.138 s. vs W57 the compact packed
  decode raises expand time 738.855 -> 905.934 s (+167 s) while parallel sort
  helps 324.454 -> 151.788 s (-173 s); net +40.75 s (+3.1%).
- **W64 prep partly delivered, projection not met**: parse columns 556 vs
  1,108 s (0.502x) and post-vocab finalize 194 vs 365 s (0.532x) confirm the
  bounded team/concurrent hashing, but the vocab stage measured 1,462 vs 986 s
  (1.483x slower; `workers=32 groups=6`, same sizes/fragment counts), so total
  prep fell only 3,957.72 -> 3,704.474 s (0.936x), not the ~2.55 ks directional
  projection. The compact-inverse/lift and vocab measurements are contended.
- **W65 Route net win, mixed occupancy**: Route 2,124.385 vs 2,762.964 s
  (-638.58 s; vs W65's ~2,045 s projection +3.9%), with decode 530.198 vs
  1,049.378 s (199.44 vs 116.63 avg cores), witness 10.93 vs 22.49 s,
  `direct=0`, `stage_batches=858`, chunk passes 2,790 / tasks 3,211,566.
  However refine encode wall 933.409 vs 1,102.234 s while avg cores fell to
  75.34 vs 117.26, root encode rose 391.533 vs 343.405 s at 62.40 vs 70.64 avg
  cores, and dictionary_typemeta root census cost 39.024 vs 15.276 s.
- **W62 single-order pipeline win**: one order per job (10,171 calls,
  84,966,237,833 descriptors once; Run order 0) and one row expansion; Wires+Run
  5,752.096 vs 7,616.153 s (0.7552x), overlap stream 5,634.587 vs 7,536.243 s,
  emits before all scans 499, lane occupancy 0.711, one expansion; grid/cert
  semantic counters identical to W57 (`closed_runs`, `m11_samples_seed`,
  `position_reads=0`, `cache_verify_mismatches=0`, `cert_ops/bytes`).
- **W63 fragment v2 exact; bounded fan-in assembly regression**: v2 eliminates
  exactly 4,167,864,352 fragment bytes (`m11` 490,337,464×8 + `m12`
  30,646,092×8 - 512×8 headers), fold improves to 275.344 s with
  `workers_cap=16`, and fan-in is bounded at 64 FDs / 64 fan-in / depth 2 with
  credit 251,658,240 <= 1,006,632,960. But assembly rose 853.31 -> 1,394.414 s
  (+63.4%): ingest improved slightly (579.893 vs 591.708 s; m11/m12 ingest
  10.906/1.287 vs 16.763/1.623 s), while `XSA_CHI_UNION_EXTERNAL`
  `count_s` rose 36.943 -> 382.222 s and `encode_s` 78.546 -> 283.461 s (total
  +550 s). This new 100 GB fan-in cost is a one-day blocker/caveat for W63,
  not an exactness failure (all chunk bytes and output are exact).
- **Post-helper tail** rose 1,365.08 -> 1,854.299 s (1.365x), driven entirely
  by assembly (+541.10 s); fold/hash/group-journal/finish are similar or better.
- **Shared-host timing**: load peaked at 233.67 and other W70/W71/W72 fleet
  lanes were observed compiling/running; wall/CPU deltas are observations, not
  controlled speedups. Exactness, counters and hashes are deterministic and
  independently checked.

## 8. What is NOT claimed / residual blockers

1. **One-day still blocked**: full ordinary default pipeline is **13,517 s =
   2.0462x the 6,606 s budget** (better than W57 2.3877x); the range-fragment
   portion is **9,812.526 s = 1.4854x**, prep 3,704.474 s = 0.5608x, and
   Wires+Run 5,752.096 s = 0.8708x budget.
2. **W63 bounded fan-in assembly regression** (+541.10 s vs W57; chi union
   count/encode) needs a follow-up lane; no production edit here.
3. **W64 vocab/prep projection** did not hold on this arm (vocab 1,462 s vs
   W57 986 s; W64 projected ~550 s); parse/finalize gains are confirmed.
4. **W65 encode occupancy** (avg cores 75.34 vs W57 117.26; root encode and
   dictionary census slower) remains a trade inside the net Route win.
5. **Range-partition caveat**: 401/512 boundaries differ from W37/M5 (plan
   identical W57/W47 `d2c1b61d…`); per-range canonical verify/convert applies
   exactly to the **111/111** matched ranges; all 512 pass standalone chunk
   selfcheck and are 512/512 SHA-identical to W47/W57, and global parity is
   proven by `cmp_rc=0` and identical plan/ranges/trailer.
6. **Shared-host contention** as recorded above; timings are contended.
7. **Inherited blockers unchanged**: Pile working-disk/repair cap and one-day
   wall remain tracked; no production/default/Lean/Emender/Tier-2/
   Architecture-B/token-view changes were made here; no push/merge.

## 9. Verification, reproduce and artifacts

Run from the receipt root (or pass `--receipt .`):

```
python3 scripts/build_metrics.py
python3 scripts/verify_w69.py --arm /mnt/nvme1n1/erikg/w69/100g-default --receipt .
python3 scripts/verify_bundle.py \
  --root /tmp/w69-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-e08d7aki/bundle \
  --expected 8e44d46105a703dae00ed8ac67bc8fa85e2e4428235c72a2355126bec7afa95b --name default
# optional chunk re-verification: scripts/verify_chunks_w69.sh
```

`logs/verification.txt`:
`W69_DEFAULT_FULL_100G_GATE_PASS identity=git5ee3889a+dirtyfalse+bundle8e44d461+binfa37521c
command=ordinary_default_no_private_env_flags pin=312958d1f52a4793 size=69146841904
rc=0 cmp_rc=0 geometry=groups512/workers256/lanes256 slots22104849 target16579293
wide=ACTIVE pool=team256 lookahead=L128/G3/bin513 paged=1 shared_plan=1 route_builds=1
jobs=10171 bands_in=1404 frontier_reserved=6898 frontier_peak=737 route_wall_s=2124.385
w60=compact+dictionary_typemeta w68_lift_slab=complete1/evictions0/reloads0
w64_prep_workers=32
w65_route=decode_chunk_passes2790/tasks3211566/stage_batches858/direct0/witness10.93s
w62_order=once10171/run0/rows100000000000 job_pipeline=1
one_expansion=checked512/primary_wires512/fallback0/position_reads0 row_expansions=1
w63_fragment=v2_512/512 fanin=64/fd_cache64/depth2 fold_workers_cap16
chunks=369287/38403890676 raw=24185339204 contexts=512/512_text_at_calls0
journal=v4/chi-only/tail-v2/512_groups chunk_selfcheck=512/512
matched_verify=111/111 matched_convert=111/111 wall_full_s=13517 prep_s=3704.474
range_fragment_s=9812.526 wires_run_s=5752.096 vs_w57=0.8570x vs_one_day=2.0462x
maxrss_kib=450737616 pss_peak_kib=451061480 load_peak=233.67`.

- Identity: `identity/` (build log/time, version.json/txt, xsa.sha256,
  MANIFEST-build.sha256, bundle path/verify, guard, chi tools/selftest,
  git-head.txt, git-status-before.txt, README.txt).
- Run/monitor logs: `logs/` (`command.sh`, arm-time/stdout/stderr/rc,
  start/end UTC+epoch, PIDs, sampler/pss scripts and TSV samples, waiter.log,
  load/mem/free/concurrent before/during/after snapshots, `stages.stderr`,
  `assemble.stderr`, `fold.stderr`, `journal.json`, `groups.ndjson`,
  `range-plan.txt`, `ranges.txt`, `errors.log`, `checkpoint.journal`,
  `columns.txt`, `columns-timing.json`, `fragment-v2.txt`, `contexts.txt`,
  `chunks.txt`, `journal-checks.txt`, `disk-usage.txt`,
  `default-fast-stack-guard.log`, `verification.txt`).
- Verification artifacts: `logs/verify/` (`index.sha256`, `index-size.txt`,
  `reference.sha256`, `cmp-rc.txt`, `cmp.txt`, `sha-time.txt`, `cmp-time.txt`,
  `chunk-selfcheck.txt/.time.txt/.rc`, `chi-file-sha256.txt`,
  `chi-file-sha256-check.txt`, `matched-ranges.txt`,
  `matched-w47-byte-identical.txt`, `chunk-verify-matched.txt/.rc`,
  `chunk-convert-matched.txt/.rc`, `chi_chunks_selfcheck`).
- Scripts: `scripts/` (`verify_w69.py`, `verify_chunks_w69.sh`,
  `build_metrics.py`, `verify_bundle.py`, `chi_witness_chunks_test`,
  `chi_chunks_selfcheck.cpp`, `chi_chunks_selfcheck.sha256`).
- Metrics: `metrics/metrics.json`.
- Scratch preserved for inspection: `/mnt/nvme1n1/erikg/w69/100g-default`
  (scratch 341,273,145,655 B, output 69,146,841,904 B).
