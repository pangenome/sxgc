# W76: fresh ordinary-default full 100 GB exact gate on merged main `69887343`

Base: `main` `69887343ff0b66af056688f767c6067c47338e6c` ("docs: record W75
vocab/root-census fix"), which merges W70 fragment v3 m13 24-byte staging and
bounded direct m1 block path, W71 parallel lift expand/scatter on the complete
resident slab, W72 compact carry ledger default, W73 bounded tail-v2 fold
credit/spill and tail-list transport, W74 bounded exact chi-union FdCache and
merge-tree fix, W75 vocab direct-output / parallel dictionary root census, plus
W60-W68. Isolated worktree only; **no production edits**; receipt commit only;
no push/merge; no Emender/Tier-2/Architecture-B edits; no accepted artifact
modified or deleted. The build is the **fresh clean ordinary default** (no
`XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`), and the run is the
**ordinary default `xsa build` command shape** (no `--pfp`, no internal
`--range-native-*`, no `--expected-sha`/`--expected-size`, no private env).

## 0. Result in one paragraph

The freshly built unconditional default `xsa build` completed the full 100 GB
exact gate with **`rc=0`**, exact canonical output pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, size
**69,146,841,904 B**, and external **`cmp_rc=0`** against the certified
reference container. Plan (`d2c1b61d…`, 50,180 B), ranges and trailer
(`ad23d48b…`, 2,305,821,176 B) are **byte-identical to W57/W47**, all 512
per-range `chi` files are **512/512 SHA-256 identical to W47 and W57**, and
all five compact columns are **byte-identical to W69**. GNU wall was
**3:32:28 (12,748 s epoch; GNU 12,748 s)** vs W69 13,517 s (**0.9431x**,
-769 s) and W57 15,773 s (**0.8082x**), and **1.9298x the 6,606 s one-day
budget**; range-fragment portion **10,677.640 s = 1.0882x W69, 0.9037x W57,
1.6164x budget**; prep **2,070.360 s = 0.5589x W69, 0.5231x W57, 0.3134x
budget**. The gains are concentrated in the merged lanes: **W71 lift** total
**541.157 s vs W69 1,348.138 s (0.4014x)**, expand **82.930 s vs 905.934 s
(0.0915x)** with `expand_team_sum=67`/`expand_lanes_max=32`, slab complete and
zero evictions/reloads; **W75 vocab** **630.921 s vs 1,462.070 s (0.4315x)**
with `payload_spool=0` and **root census 5.370 s vs 39.024 s (0.1376x)**;
**W74 assembly** **811.659 s vs 1,394.414 s (0.5821x W69; 0.9512x W57)** with
bounded FdCache counters `fd_cache_opens=4,163,893`, `evictions=4,163,829`,
`hits=1,802,129`, block 7,680 B, credit 503,316,480 B, fan-in 64/depth 2; and
**W70/W72 disk** work total **101,008,097,212 B vs W69 110,145,026,412 B
(-9,136,929,200 B)** with **512/512 fragment v3**, m13 24-byte staging
(`fragment_bytes=55,738,673,421 B`, -6,900,042,920 B vs W69 v2), m1 direct
30,645,581 / seam 511 blocks, and compact carries only (`512 × 8,336 B =
4,268,032 B`, no `full.*`/`chi-carry`/`writer-carry`). **W73 bounded fold**
ran `source=list argv_tail_paths=0 argv_bytes=329`, `workers_cap=16`,
`workers_used=16`, credit 660,000,162,816 B, zero spills, exact trailer. Route
build (2,525.081 s vs W69 2,124.385 s, 1.1886x) and Wires+Run (6,766.693 s vs
5,752.096 s, 1.1764x) were **slower than W69 under much heavier shared-host
contention** (load1 peak **507.86** vs W69 233.67; concurrent W79 10 GB plan,
W80 parse, W81 1 GB range-fragment and a fresh compile were observed); their
exact counters and outputs are deterministic and identical. **W76 default full
gate PASS** (rc0 + exact pin/size + external cmp); the W69/W63 assembly
regression, W69/W64 vocab and W69/W65 root-census regressions are resolved; the
one-day wall is still blocked at 1.9298x.

## 1. Fresh clean default build and identity

Clean worktree at `69887343ff0b66af056688f767c6067c47338e6c` (`git status
--porcelain` empty before build; receipt files were added only after identity
capture), isolated target `/tmp/w76-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w76-target-default \
  /usr/bin/time -v -o identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **4:38.38**
(user 425.79 s, sys 38.10 s, max RSS 3,435,124 KiB,
`identity/build-default.time.txt`, exit 0). Bundle:
`/tmp/w76-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-512e4t68/bundle`
(`identity/bundle-path.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=69887343ff0b66af056688f767c6067c47338e6c dirty=false source_sha256=fc58ab984c682715400f19602074a83c2e23ebdf530cc1ed2d6310cf0826a75e bundle=e83dcd1978237676cb7f7ef9646ea1e1e6222d6bd6de23febf016f5c51e8c04a` |
| binary SHA-256 | `7b9d35f57ed7eec5ec545db4b9fd6fc3a31cb45df5c750bbe25e3b5508d3c1aa` |
| bundle SHA-256 (of MANIFEST) | `e83dcd1978237676cb7f7ef9646ea1e1e6222d6bd6de23febf016f5c51e8c04a` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| chi tools | `chi_witness_chunks_test` `70fcb13e…`; `chi_chunks_selfcheck` `74b75ed9…` |
| chi selftest | `CHI_CHUNKS_SELFTEST_PASS roundtrips=770 determinism=136 queries=2400 refusals=24 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025 cursor_merges=7060 append_merges=6 append_determinism=4 fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4 synthetic512_windows=64` |

Every build and run used an `env -i` environment with no `XSA_BUILD_*`, no
`PFP_*` and no `ONE_EXPANSION_*` env. `source_sha256=fc58ab98…` is the merged
W70-W75 tree at `69887343`; the W74 unit test adds the synthetic
512-fragment/64-window case (`synthetic512_windows=64`, roundtrips 770 vs W69
258).

## 2. Ordinary default full 100 GB command and monitoring

Exact wrapper (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w76/100g-default`:

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w76-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w76/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w76/100g-default/out/index
```

- No `--pfp`, no `--range-native-*`, no `--expected-sha`/`--expected-size`, no
  private env (asserted by `scripts/verify_w76.py` against `logs/command.sh`).
- Detached under `setsid nohup` with a 60 s process/load/free sampler
  (including prep child `pfp_parse`/`pfp_lift` comm/RSS), a 30 s
  `smaps_rollup` PSS sampler for `range_fragment`, and a waiter. 207 arm
  samples and 172 PSS samples were captured (`logs/samples.tsv`,
  `logs/pss-samples.tsv`). PID table: wrapper/setsid 2118489,
  `/usr/bin/time` 2118494, `xsa` 2118495, helper `range_fragment` 2158511
  (fold child 2439202, assemble child 2452418), samplers/waiter
  2118536/2118537/2118538 (`logs/pids-captured.txt`).
- Inputs: raw `/mnt/nvme2n1/erikg/pile-head100.txt` 100,000,000,000 B;
  map `/mnt/nvme2n1/erikg/pilemap100`; read-only canonical reference
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  (69,146,841,904 B, SHA-256 `312958d1…`; not modified).
- Start `2026-12-20T03:11:44Z` (epoch 1797736304) -> end
  `2026-12-20T06:44:12Z` (epoch 1797749052); waiter done
  `2026-12-20T06:44:19Z`.

## 3. Exact result

- `rc=0`, GNU time `Exit status: 0`; `logs/arm-time.txt`: wall **3:32:28
  (GNU 12,748 s; epoch delta 12,748 s)**, user 892,073.77 s + sys 69,038.44 s
  = **961,112.21 CPU-s (75.39 avg cores; GNU 7539%)**, max RSS
  **461,723,196 KiB (~440.6 GiB)**, sampled PSS peak **461,875,462 KiB**
  (anon 261,405,696; file 218,886,244), major/minor faults 146,010,384 /
  2,532,003,888; FS inputs/outputs 1,378,267,520 / 3,707,029,072.
- External `sha256sum`: `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (`logs/verify/index.sha256`); exact size 69,146,841,904 B
  (`logs/verify/index-size.txt`).
- **External `cmp_rc=0`** against the certified reference
  (`logs/verify/cmp-rc.txt`, empty `cmp.txt`, 25.07 s, `cmp-time.txt`); the
  reference SHA-256 is the same pin (`logs/verify/reference.sha256`).
- Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
  (50,180 B), ranges (`ranges.txt`, 58,852 B) and trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) are **byte-identical to W57** (and W47).
- Per-range chi parity: all **512/512** per-range `chi` files are SHA-256
  identical to W47 and W57 (`logs/verify/matched-w47-byte-identical.txt`), and
  external `sha256sum` over all 512 files equals every `groups.ndjson` record
  (`files=512 unique=512 mismatches=0 bad=[]`).
- Columns: parse.u64 `0c8ee022…` (12,725,338,016 B), typemeta `6858f628…`
  (18,563,165,389 B), inverse `30ae91c2…` (12,725,338,016 B), histogram
  `d8bd9ad3…` (2,048 B), vocab `64bfd881…` (117,967,420,633 B) are
  **byte-identical to W69**.

## 4. Default geometry, policy and contract evidence

Raw lines are in `logs/stages.stderr`, `logs/errors.log`,
`logs/assemble.stderr`, `logs/fold.stderr`, `logs/features-w70-w75.txt`,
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
  publishes=1`; exactly one `RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=2525.081371
  cpu_s=244729.795442 maxrss_kib=219599392` and
  `RANGE_FRAG_ROUTE_PHASES view_s=219.134509 route_s=2300.860476
  root_census_s=5.370056 root_plan_s=0.371356 root_encode_s=347.301867
  refine_s=1929.729707 refine_decode_s=551.047450 refine_encode_s=1361.122745
  refine_space_s=3.952749 refine_parents=2315 refine_steps=11566
  refine_splits=2315 refine_write_offsets=173378553358 root_buckets=36590
  final_bands=10171 max_depth=555 refined_offsets=173378553358
  root_offsets=84966237833 posting_extent=162447153728
  posting_peak=162447153728 posting_ram=0 workers=256`; plan
  `RANGE_FRAG_PLAN n=100000000001 m=3181334488 jobs=10171 ranges=512
  requested=512 target=100000000` and `RANGE_FRAG_PLAN_PHASES plan_s=48.566464
  ... parallel_workers=256`.
- **W60 compact columns / dictionary census**: `logs/columns.txt`:
  `parse.u64` 12,725,338,016 B (`XSCIDS01 m=3181334488 k=2062573925 width=4`);
  `typemeta` 18,563,165,389 B (`XSCTYP01 k=2062573925 m=3181334488
  n=100000000000 terminal_id=862800296 freq_width=4 stride_width=5`);
  `inverse` 12,725,338,016 B (`XSCINV01 m=3181334488 width=4`); `vocab`
  117,967,420,633 B; `histogram` 2,048 B. Columns total **161,981,264,102 B**
  (same as W69; all five byte-identical). `PFP_VIEW_SCRATCH
  scratch_bytes=74363693677 stride_bytes=0 input_parse_bytes=12725338016
  input_vocab_bytes=117967420633` proves View reads the packed tape;
  `PFP_RADIX w=555 buckets=247681 ranges=10171 dictionary=2062573925
  census_bytes=625597046982 census_s=556.417506
  refined_offsets=173378553358 ... source=dictionary_typemeta
  root_offsets=84966237833 root_census_s=5.370056 census_unit=logical_key_bytes
  max_depth_used=555 multiword_buckets=0 target=16579293`.
- **W68 compact-lift slab + W71 parallel expand**: `PFP_LIFT
  lower=3181334488 upper=102360138 words=98154385 ranges=67
  slots=3074358816 counted=routed=ordered=3074358816 shared_groups=16270772
  ranks=3181334488 posting_bytes=49189741056 array_bound=116005505584
  lower_resident_bytes=12725338016 slab_pages=6213544 slab_pages_needed=6213544
  slab_complete=1 slab_evictions=0 slab_reloads=0`; `XSA_SHAPE site=lift
  choice=resident footprint=25450675904 grant=662385500160
  reason=footprint_fits_grant margin=457039589376 sequential_footprint=12932619888
  inverse_bytes=12725338016 sink_arrays=207281872`; `PFP_LIFT_TIME view=12.249
  count=59.974 plan=0.000 route=190.354 sort=165.859 expand=82.930
  finish=29.791 total=541.157 waves=3 team_sum=96 expand_team_sum=67
  expand_lanes_max=32 ranges=67 slots=3074358816 extent=3074358816
  workers=32`; `PFP_LIFT_LANES` waves 1/2/3 report
  `expand_lanes=expand_team=32/32/3` (wave ranges 32/32/3), summing to 67.
- **W75 vocab/root census**: `PFP_VOCAB_BUCKETS k=2062573925
  bytes=117967420633 source_ranges=6 target_ranges=1 source_pages=23775531
  source_bytes=97384572928 fragments=2062573925 request_spool=49501774200
  payload_spool=0 block=1048576 workers=32 groups=6`; `XSA_SHAPE site=vocab
  choice=buckets footprint=136530586022 grant=662137230336
  reason=forced_buckets margin=41383576896 sequential_footprint=183969786225
  request_bytes=49501774200 tagged_payload_min=134468012025`; `PFP_VOCAB
  k=2062573925 bytes=117967420633 sha=64bfd881efb63686c22709ac62ec63172de7dd58a7f7aa84fa43c1101706975b`.
  `PFP_ROUTE_OCCUPANCY` reports `root_counted_lane_min=224908794
  root_counted_lane_max=392573654 root_routed_lane_min=224908794
  root_routed_lane_max=392573654`; root census is **5.370 s vs W69 39.024 s
  (0.1376x)** and cheaper than View census 34.743 s.
- **W64 prep workers**: `PFP_PARSE ... workers=32` (phase sum 445.635 s, vs
  W69 455.904 s), two `PFP_ID_PARSE ... workers=32` (phase sums 13.977/0.206 s
  in `logs/errors.log`; W69 12.060/0.204 s),
  `PFP_LIFT_TIME ... workers=32`, `PFP_VOCAB_BUCKETS ... workers=32 groups=6`.
- **W65 Route occupancy/work**: `PFP_ROUTE_OCCUPANCY team=256
  root_encode_lanes=89 root_encode_enc_type=512 root_encode_cpu_s=25067.804037
  root_encode_wall_s=347.301867 root_encode_avg_cores=72.18
  refine_decode_cpu_s=118594.418838 refine_decode_wall_s=551.047450
  refine_decode_avg_cores=215.22 refine_encode_cpu_s=79604.085010
  refine_encode_wall_s=1361.122745 refine_encode_avg_cores=58.48
  refine_witness_s=7.618156 refine_witness_cpu_s=915.817619
  refine_encode_batches=858 refine_encode_threads_min=34
  refine_waves_min=1 refine_waves_singletons=204 refine_encode_direct=0
  refine_decode_chunk_passes=2790 refine_decode_chunk_tasks=3211566
  refine_encode_stage_batches=858 refine_encode_stage_out_peak=596354200`.
  (W69: decode 530.198 s at 199.44 avg cores, encode 933.409 s at 75.34 avg
  cores, witness 10.928 s; the W76 Route wall rise is contended.)
- **W62 single-order pipeline / one expansion**: `RANGE_FRAG_JOB_PIPELINE
  jobs=10171 ranges=512 order_calls=10171 order_desc=84966237833
  expand_rows=100000000000 rows=100000000000 tiles=51843401
  order_s=277081.057300 grid_s=222934.431110 tile_plan_s=9048.688627
  expand_s=722475.275729 sink_s=91145.972723 scan_wall_sum=61984.645592
  emit_wall_sum=100114.492566 pool_cap=5658841344
  peak_retained_slots=5646008781 boundary_probes=511
  boundary_desc=5050134714 phase_jobs=10171 phase_m11=490337464`;
  `RANGE_FRAG_JOB_BOUNDARY ranges=512 probes=511 descriptors=5050134714
  wall_s=41.218363`; `RANGE_FRAG_OVERLAP ranges=512 lanes=256 scans=512
  emits=512 rows=100000000000 order_calls=0 order_desc=0
  expand_rows=100000000000 order_s=0.000000 expand_s=722475.275729
  order_pass_calls=10171 order_pass_desc=84966237833
  order_pass_s=277081.057300 job_pipeline=1`;
  `RANGE_FRAG_OVERLAP_PHASES schedule=lpt stream_wall_s=6612.841252
  scan_wall_sum=61984.645592 emit_wall_sum=100114.492566
  lane_occupancy=0.727479 total_cpu_s=670982.975371 avg_cores=101.466669
  first_emit_start_s=183.741839 last_scan_end_s=6378.908012
  last_emit_end_s=6611.595023 overlap_s=6195.166173
  emit_before_all_scans=499 pending_peak=38 ready_queue_peak=22
  credit_hits=0 scan_inflight_peak=256 ready_credit=256 scan_window=256
  job_pipeline=1 order_workers=256 expand_threads=128 active_range_cap=16
  pool_cap=5658841344 peak_retained_slots=5646008781`;
  `RANGE_FRAG_WIRES ranges=512 runs=31381597694 fresh=426 open=85
  wires_s=6726.023256 lane_prepare_s=21.236447 order_calls=10171
  order_desc=84966237833 expand_rows=0 order_s=277081.057300
  expand_s=0.000000`; `RANGE_FRAG_WIRES_PHASES lane_prepare_s=21.236447
  oversize_scan_s=6612.841252 retained_scan_s=0.000000 compose_s=0.117676
  replay_s=0.000000 save_s=0.450993 wires_s=6726.023256 lanes=256 ranges=512`;
  `RANGE_FRAG_RUN ranges=512 lanes=256 rows=100000000000 order_calls=0
  order_desc=0 expand_rows=100000000000 order_s=0.000000
  expand_s=722475.275729 wall_s=6612.841252`; `RANGE_FRAG_RETAIN
  retained_ranges=0 nonretained_ranges=512 replayed=0 replay_rows=0
  replay_order_calls=0`; all 512 `RANGE_FRAG_SCAN` lines `retained=0
  overlap=1 job_pipeline=1` (load sum 84,966,237,833, range
  133,531,720..186,400,877), all 512 `RANGE_FRAG_RANGE` lines `overlap=1
  job_pipeline=1 group_bytes=0`; `ONE_EXPANSION_GRID enabled=1 ranges=512
  checked=512 fallback=0 primary_wires=512 rows=100000000001
  local_runs=31381597779 closed_runs=31381597694 ownership=1
  m11_samples_seed=490337464 position_reads=0 cache_verify_mismatches=0
  after_head=84966237833 cert_ops=2589075429 cert_bytes=6362668980`;
  `ONE_EXPANSION_GRID_CERT ops=2589075429 after_head=2062573925
  bytes=6362668980 cpu_s=3492.132817`; `PFP_WIRES_RUN_CERT parallel=1
  threads=256 wall_s=24.481369 cpu_s=3492.132817 ops=2589075429
  after_head=2062573925 bytes=6362668980`; `PFP_WIRES_RUN_POLICY schedule=lpt
  lanes=256 ranges=512 ready_credit=256 scan_window=256 cert_threads=256
  stream=1 bounded_queue=1 default_activation=ACTIVE`;
  `RANGE_FRAG_SESSION_PHASES plan_s=48.569211 wires_s=6766.693406
  run_s=0.000032 session_wall_s=9347.424037`.
- **W70 fragment v3 / m13 24-byte staging / m1 direct**:
  `logs/fragment-v3.txt` and independent 512-header read: all **512/512**
  fragments `XSBFRG01` version **3**, `fragment_bytes=55,738,673,421`
  (W69 v2 62,638,716,341; delta **-6,900,042,920 = -862,898,581×8 +
  512×6,144**), `block_count=30,646,602`, `m11_count=490,337,464`,
  `m12_count=30,646,092`, `m13_count=862,898,581`,
  `m13_stage_dir_bytes=3,145,728`. Assembly
  `BOUNDARY_CONCAT_PROFILE ... blocks=30646092 lanes=256 queue=650
  m1_direct_blocks=30645581 m1_seam_blocks=511` (sum equals block_count);
  `BOUNDARY_ASSEMBLE_PROFILE payload_bytes=29247940928
  directory_bytes=490337472 blocks=30646092 m11=490337464 m12=30646092
  m13=862898581 chi_raw=24185339204 chi_distinct=24185339204 chi_overlaps=0
  chi_runs=512 lanes=256`.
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
  argv_tail_paths=0 argv_bytes=329 credit_bytes=660000162816`; `BALANCED_FOLD
  shards=512 merges=511 rows=100000000001 acc_bytes=4252773328
  acc_sha256=534ad2831d929e519cdfbb8acbc49b52528c1f2f3ababc2269bfe7eeed1d5473
  workers_cap=16 workers_used=16 acc_heap_bytes=18916134208
  credit_bytes=660000162816 resident_peak_bytes=19318964328 spill_files=0
  spill_files_deleted=0 spill_bytes=0 spill_bytes_read=0 spill_peak_bytes=0`;
  `RANGE_FOLD tails=512 ... bytes=2305821176 contract=xsa-range-tail-v2
  credit_bytes=660000162816 workers_used=16 spill_files=0
  spill_files_deleted=0 spill_bytes=0 spill_peak_bytes=0`. No `fold.spill.*`
  or tail-list leftovers; `state/` empty; trailer byte-identical to W57.
- **W74 bounded chi-union**: `XSA_CHI_CHUNK_MERGE fragments=512 chunks=369287
  ranges=64 windows=32768 max_active=512 max_block_bytes=7680
  cursor_buffer_credit_bytes=503316480 budget_bytes=1006632960
  reader_files=512 reader_fds=64 fd_cache_max=64 fd_cache_opens=4163893
  fd_cache_evictions=4163829 fd_cache_hits=1802129 fanin_limit=64
  max_tree_fanin=64 max_tree_depth=2`; `XSA_CHI_UNION_EXTERNAL
  reason=auto_raw_exceeds_grant chunk_source=grant fragments=512 runs=512
  ranges=64 raw=24185339204 distinct=24185339204 duplicates=0
  chunk_values=7864320 generation_workers=1 generation_s=107.338219
  count_s=60.630139 encode_s=115.323333 peak_rss_kb=592452`;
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
  chunks=369287 bytes=38403890676` (rc 0, 12:23.25). External chi file SHA
  check `files=512 unique=512 mismatches=0 bad=[]`; 512/512 SHA identical to
  W47 and W57. The plan equals W47/W57, so 111/512 range boundaries match
  W37/M5; canonical `chi_witness_chunks_test verify` on all **111/111:
  `exact=1`**, and `convert` outputs **111/111 `BYTE_IDENTICAL`** to our chunk
  files (`logs/verify/chunk-verify-matched.txt`, `chunk-convert-matched.txt`,
  rc 0); global exactness is proven by `cmp_rc=0` and identical
  plan/ranges/trailer.

## 5. Phase timings and comparison vs W69 / W57 / one-day

All timings are from `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, GNU time and file mtimes (`logs/columns-timing.json`,
`metrics/metrics.json`).

### 5.1 W76 full default pipeline

| phase | W76 default | note |
|---|---:|---|
| GNU wall (03:11:44Z -> 06:44:12Z) | **12,748 s** (`3:32:28`) | epoch delta 12,748; GNU 12,748 |
| CPU user + sys / avg cores | 961,112.21 s / **75.39** | GNU 7539%; heavily contended |
| **pre-helper parse/vocab/columns setup** | **2,070.360 s** | 34:30 |
| — parse columns (raw -> parse.u64/typemeta) | 552.797 s | W69 556.074 s (0.9941x) |
| — id-parse / lift / compact inverse | 683.354 s | W69 1,492.152 s (0.4580x); `PFP_LIFT_TIME 541.157 s` |
| — vocab (`PFP_VOCAB_BUCKETS`, groups=6) | 630.921 s | W69 1,462.070 s (0.4315x); `payload_spool=0` |
| — post-vocab column finalize / handoff | 203.288 s | W69 194.178 s (1.0469x) |
| **range-fragment portion (helper start -> end)** | **10,677.640 s** | 2:57:58; 1.0882x W69 |
| — helper run-native (`RANGE_NATIVE_SELF`) | 9,405.828 s | W69 7,958.227 s |
| — View (`PFP_VIEW_PHASES`) | 209.445 s | census 34.743 / scatter 59.632 / plcp 113.178 / rmq 1.891; scratch 74,363,693,677 B |
| — Route build (`builds=1`) | **2,525.081 s** | view 219.135 / route 2,300.860 / root_x 347.302 / refine 1,929.730 |
| — plan phase (`RANGE_FRAG_PLAN_PHASES`) | 48.566 s | jobs 10,171 / ranges 512 |
| — Wires+Run (W62 session wires phase) | **6,766.693 s** | stream wall 6,612.841; Wires line 6,726.023; Run line 6,612.841 |
| — session wall (`RANGE_FRAG_SESSION_PHASES`) | 9,347.424 s | route 2,525.081 + plan 48.569 + wires 6,766.693 + overhead |
| **post-helper tail** | **1,271.812 s** | 21:12 |
| — helper exit wait | 18.515 s | |
| — fold (`RANGE_FOLD tails=512`) | 295.198 s | trailer 2,305,821,176 B; list transport, 0 spills |
| — gap to assembly | 5.995 s | |
| — assemble (`RANGE_FRAG_ASSEMBLE_PHASES`) | **811.659 s** | m5/chi union; `SXI2_PASS`; W74 fan-in |
| — hash (assemble -> journal.json) | 47.602 s | |
| — group journal/checkpoint | 46.928 s | |
| — finish/cleanup | 45.916 s | |

### 5.2 Comparison (honest, shared-host observation)

| quantity | W76 default full 100 GB | W69 default full 100 GB | W57 default full 100 GB | W76/W69 | W76/W57 / note |
|---|---:|---:|---:|---:|---|
| full pipeline wall | **12,748 s** | 13,517 s | 15,773 s | **0.9431x (-769 s)** | **0.8082x (-3,025 s)**; vs 6,606 s budget **1.9298x** |
| CPU total / avg cores | 961,112.21 s / 75.39 | 873,282.87 s / 64.61 | 1,589,287.89 s / 100.76 | contended | more CPU time in slower Route/Wires |
| GNU max RSS / PSS peak | 461,723,196 / 461,875,462 KiB | 450,737,616 / 451,061,480 | 458,183,784 / 458,146,908 | 1.0244x / 1.0240x | +2.4% |
| PSS anon / file peak | 261,405,696 / 218,886,244 KiB | 259,134,640 / 219,111,112 | 261,094,428 / 213,410,818 | +0.9% / -0.1% | |
| pre-helper setup | **2,070.360 s** | 3,704.474 s | 3,957.72 s | **0.5589x (-1,634.11 s)** | 0.5231x W57; 0.3134x budget |
| — parse columns | 552.797 s | 556.074 s | 1,108.18 s | 0.9941x | 0.4988x W57 |
| — id-parse / lift / inverse | 683.354 s | 1,492.152 s | 1,498.54 s | **0.4580x** | **0.4560x W57**; lift total 541.157 s |
| — vocab | 630.921 s | 1,462.070 s | 986.23 s | **0.4315x** | **0.6397x W57** |
| — post-vocab finalize | 203.288 s | 194.178 s | 364.77 s | 1.0469x | 0.5573x W57 |
| range-fragment portion | **10,677.640 s** | 9,812.526 s | 11,815.28 s | 1.0882x | 0.9037x W57; 1.6164x budget |
| helper run-native | 9,405.828 s | 7,958.227 s | 10,456.826 s | 1.1819x | 0.8995x W57 |
| View | 209.445 s | 198.950 s | 198.971 s | 1.0527x | census 34.743 s |
| Route build | **2,525.081 s** | 2,124.385 s | 2,762.964 s | 1.1886x | 0.9139x W57; decode 551.047 s (215.22 avg cores), encode 1,361.123 s (58.48), root 347.302 s (72.18), witness 7.618 s |
| plan phase | 48.566 s | 44.804 s | 40.785 s | 1.0840x | contended |
| Wires + Run (session wires) | **6,766.693 s** | 5,752.096 s | 7,616.153 s | 1.1764x | 0.8885x W57; 1.0243x budget |
| — overlap stream wall | 6,612.841 s | 5,634.587 s | 7,536.243 s | 1.1736x | 0.8775x W57 |
| fold | 295.198 s | 275.344 s | 321.72 s | 1.0721x | 0.9176x W57 |
| assembly | **811.659 s** | 1,394.414 s | 853.31 s | **0.5821x (-582.75 s)** | **0.9512x W57**; chi_count 60.630 vs 382.222, chi_encode 115.323 vs 283.461 |
| post-helper tail | 1,271.812 s | 1,854.299 s | 1,358.45 s | **0.6859x** | 0.9362x W57 |
| work disk (`range-fragment`) | **101,008,097,212 B** | 110,145,026,412 B | 114,312,879,793 B | 0.9171x | 0.8836x W57; -9,136,929,200 B |
| output | 69,146,841,904 B | 69,146,841,904 B | same | 1.000x | exact pin |
| fragments / columns | 55,738,673,421 / 161,981,264,102 B | 62,638,716,341 / 161,981,264,102 B | 66,806,580,693 / 218,370,548,689 B | -6,900,042,920 / 0 B | columns byte-identical W69 |
| retained work + output | 170,154,939,116 B | 179,291,868,316 B | 183,459,721,697 B | -9,136,929,200 B | |
| load1 sampled first/peak/last | 6.41 / **507.86** / 22.82 | 5.85 / 233.67 / 9.46 | 8.05 / 379.14 / 12.84 | | much heavier shared-host contention |

**Contention caveat (honest):** the host was shared and heavily loaded
throughout this arm: sampled load1 first/peak/last **6.41 / 507.86 / 22.82**
(W69 5.85 / 233.67 / 9.46). `logs/concurrent-during-arm-0349.txt` and
`logs/concurrent-during-arm-0523.txt` captured concurrent fleet lanes W79
(10 GB plan `range_fragment` / `xsa build --pfp`), W80 (`pfp_parse_v2_cap16`,
10 GB parse), W81 (1 GB `range_fragment` base), plus a fresh `xsa_finish`
compile, while the W76 helper itself used ~86-90 of 256 cores in Wires+Run.
Route refine encode rose 933.409 -> 1,361.123 s while avg cores fell 75.34 ->
58.48; Wires scan_wall_sum rose 48,963.083 -> 61,984.646 s (+26.6%) and
emit_wall_sum 86,211.233 -> 100,114.493 s (+16.1%). These wall/CPU deltas are
contended observations, not controlled speedups or regressions; exact counts,
hashes and the output are deterministic and independently checked. The W71,
W74 and W75 improvements were measured in the same run under the same
contention (W74 assembly 811.66 s ran at load ~157 and still beats W57).

## 6. Disk and host

- Work disk at end (`work/range-fragment`): **101,008,097,212 B**:
  `full` 42,658,289,000 B (`chi` 38,403,890,676 B + tails + writer logs),
  `fragments` 55,738,673,421 B (v3), `wires` 299,545,120 B, `carries`
  4,268,032 B (512 × 8,336 B compact only), `trailer` 2,305,821,176 B,
  `logs` 600,000 B, `state` 0 B. W69 work was 110,145,026,412 B; measured
  reductions: fragments -6,900,042,920 B (W70 v3: m13 32→24 B saves
  6,903,188,648 B, staging dir adds 3,145,728 B), carries -744,596,256 B and
  `full/` -1,492,028,308 B (W72 removed `full.<g>`/`chi-carry`/`writer-carry`
  duplicates), plus small root/log/journal/group-log deltas.
- Output `out/index` **69,146,841,904 B** (hardlink to scratch/index); retained
  work + output **170,154,939,116 B**. Full scratch including ordinary column
  setup **332,136,216,566 B** (columns 161,981,264,102 B + work
  101,008,097,212 B + hardlinked index 69,146,841,904 B + directory
  accounting; W69 341,273,145,655 B).
- Host before arm: Mem available **841,506 MB** of 1,031,835 MB; free
  `/mnt/nvme1n1` 6,628,460,052,480 B, free `/mnt/nvme2n1`
  5,195,956,641,792 B, load `6.54 19.91 36.66` (shared host). During arm:
  free `/mnt/nvme1n1` min sampled **6,103,530,389,504 B** -> after
  6,281,544,089,600 B; free `/mnt/nvme2n1` min **5,187,776,905,216 B** ->
  after 5,195,283,316,736 B. After-arm load `119.19 75.31 91.14`; Mem
  available 829,608 MB; swap used 8,191 MB (full before and after, not touched
  by W76).

## 7. Differences vs W69/W57, findings and regressions (reported, not hidden)

- **W70 fragment v3 exact**: 512/512 version 3, `fragment_bytes=55,738,673,421`,
  m13 24-byte staging + 6,144 B per-fragment directory, exact m1 container
  members (`cmp_rc=0`); `m1_direct_blocks=30,645,581`, `m1_seam_blocks=511`
  (sum = 30,646,092), removing bit-concat/re-encode for 99.998% of canonical
  blocks. m13_entries_s 39.922 -> 5.473 s (assembly also benefits).
- **W71 parallel lift expand win**: lift total 1,348.138 -> 541.157 s
  (0.4014x), expand 905.934 -> 82.930 s (0.0915x), `expand_team_sum=67`,
  `expand_lanes_max=32`, complete slab 6,213,544 pages, `slab_evictions=0`,
  `slab_reloads=0`. Sort 151.788 -> 165.859 s and route 189.622 -> 190.354 s
  are flat/noise; lift prep saved ~807 s.
- **W72 compact carry default**: 512 compact `carry.<g>` (4,268,032 B) only,
  no cumulative duplicates, `REPAIR_LEDGER` compact-chi-only 2^32 prefix cap
  (repairs 88,726, max local 240), group records 3 files/group, scratch and
  state clean; removes 744,596,256 B carry work + 1,492,028,308 B full/duplicate
  bytes with unchanged plan/ranges/trailer/chi.
- **W73 bounded fold**: list transport (`source=list argv_tail_paths=0
  argv_bytes=329`) replaces all-tail argv; `workers_cap=16`, `workers_used=16`,
  credit 660,000,162,816 B passed from grant, resident peak 19,318,964,328 B
  (no spill), spill files/bytes zero, trailer exact `ad23d48b…`; fold wall
  295.198 s vs W69 275.344 s (+7.2%, contended) and better than W57 321.72 s.
- **W74 bounded chi union fixes W69/W63 assembly regression**: assembly
  1,394.414 -> 811.659 s (-582.75 s, 0.5821x W69; 0.9512x W57). Worst fan-in
  work recovered: `chi_count_s` 382.222 -> 60.630 s (0.1586x), `chi_encode_s`
  283.461 -> 115.323 s (0.4068x), `ingest_s` 579.893 -> 503.702 s,
  `m13_entries_s` 39.922 -> 5.473 s; bounded counters: `fd_cache_opens=4,163,893`,
  `fd_cache_evictions=4,163,829`, `fd_cache_hits=1,802,129`,
  `reader_fds=64`, `fd_cache_max=64`, `fanin_limit=64`, `max_tree_fanin=64`,
  `max_tree_depth=2`, block 7,680 B, `cursor_buffer_credit_bytes=503,316,480`
  <= budget 1,006,632,960. W63 fan-in is no longer a one-day blocker.
- **W75 fixes W69/W64 vocab and W69/W65 root-census regressions**: vocab
  1,462.070 -> 630.921 s (0.4315x; 0.6397x W57) with `payload_spool=0`
  (removes W69's 134,468,012,025 B payload spool + 118 GB tile round-trip);
  root census 39.024 -> 5.370 s (0.1376x W69; 0.3515x W57 15.276 s; 0.155x
  View census 34.743 s) with balanced lane counts 224,908,794..392,573,654.
  Columns remain byte-identical to W69 (`parse.u64` `0c8ee022…`, etc), and
  vocab exact bytes `64bfd881…`.
- **Route and Wires+Run slower vs W69 under heavier contention**:
  Route 2,124.385 -> 2,525.081 s (1.1886x; vs W57 still 0.9139x) with
  encode avg cores 58.48 vs 75.34 and encode wall 1,361.123 vs 933.409 s;
  Wires+Run 5,752.096 -> 6,766.693 s (1.1764x) with scan/emit wall sums up
  26.6%/16.1% and order_s 208,380 -> 277,081 s; semantic counters
  (order once/Run order 0/one expansion/rows/grid/cert) remain exact and
  identical. These are contended observations (load peak 507.86 vs 233.67),
  not attributed to W70-W75 code.
- **Post-helper tail** fell 1,854.299 -> 1,271.812 s (0.6859x), driven by
  assembly (-582.75 s); fold +19.9 s, hash -5.8 s, group journal -5.4 s,
  finish -6.4 s, exit wait -3.1 s.
- **Shared-host timing**: W79/W80/W81 and a compile were observed concurrently;
  load peaked at 507.86. Exactness, counters and hashes are deterministic and
  independently checked.

## 8. What is NOT claimed / residual blockers

1. **One-day still blocked**: full ordinary default pipeline is **12,748 s =
   1.9298x the 6,606 s budget** (W69 2.0462x, W57 2.3877x); range-fragment
   portion is **10,677.640 s = 1.6164x**, prep 2,070.360 s = 0.3134x, and
   Wires+Run 6,766.693 s = 1.0243x budget. Even the exact W71/W74/W75 gains
   do not close the 6.1 ks gap; Route/Wires/lift floors remain.
2. **Route/Wires regression vs W69 is a contended observation**, not proven
   code regression: Route +400.7 s and Wires+Run +1,014.6 s coincided with
   much higher host load and lower achieved cores; exact counters are
   unchanged. A clean-host repeat would be needed to attribute timing.
3. **View serial compact-typemeta census** remains ~34.7 s at 100 GB and is
   now larger than the 5.370 s root census; not touched by W70-W75.
4. **W75 vocab direct path condition** remains `targets==1 &&
   header+payload<=memory`; the 100 GB run satisfied it (`payload_spool=0`);
   multi-target/tight-memory keeps spool+window merge (unchanged, W75 tests).
5. **W73 top-level merge credit** remains bounded by the declared grant
   (`resident_peak_bytes=19.3 GB <= credit 660,000,162,816 B` here); a host/
   `-m` too small for a top-level merge refuses by name
   (`reason=credit_exceeded`) by design.
6. **Range-partition caveat**: 401/512 boundaries differ from W37/M5 (plan
   identical W57/W47 `d2c1b61d…`); per-range canonical verify/convert applies
   exactly to the **111/111** matched ranges; all 512 pass standalone chunk
   selfcheck and are 512/512 SHA-identical to W47/W57, and global parity is
   proven by `cmp_rc=0` and identical plan/ranges/trailer.
7. **Shared-host contention** as recorded above; timings are contended
   observations while exact counts, hashes and output are deterministic.
8. **Inherited blockers unchanged**: Pile working-disk/repair-cap and one-day
   wall remain tracked; no production/default/Lean/Emender/Tier-2/
   Architecture-B/token-view changes were made here; no push/merge.

## 9. Verification, reproduce and artifacts

Run from the receipt root (or pass `--receipt .`):

```
python3 scripts/build_metrics.py
python3 scripts/verify_w76.py --arm /mnt/nvme1n1/erikg/w76/100g-default --receipt .
python3 scripts/verify_bundle.py \
  --root /tmp/w76-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-512e4t68/bundle \
  --expected e83dcd1978237676cb7f7ef9646ea1e1e6222d6bd6de23febf016f5c51e8c04a --name default
# optional chunk re-verification: scripts/verify_chunks_w76.sh
```

`logs/verification.txt`:
`W76_DEFAULT_FULL_100G_GATE_PASS identity=git69887343+dirtyfalse+bundlee83dcd19+bin7b9d35f5
command=ordinary_default_no_private_env_flags pin=312958d1f52a4793 size=69146841904
rc=0 cmp_rc=0 geometry=groups512/workers256/lanes256 slots22104849 target16579293
wide=ACTIVE pool=team256 lookahead=L128/G3/bin513 paged=1 shared_plan=1 route_builds=1
jobs=10171 bands_in=1404 frontier_reserved=6898 frontier_peak=737 route_wall_s=2525.081
w60=compact+dictionary_typemeta columns_identical_w69=1 w68_lift_slab=complete1/evictions0/reloads0
w71_lift_expand=82.930s/expand_team_sum67/expand_lanes_max32 lift_total=541.157s
w75_vocab=payload_spool0/vocab630.921s root_census=5.370s/lane_min224908794_max392573654
w64_prep_workers=32 w65_route=decode_chunk_passes2790/tasks3211566/stage_batches858/direct0/witness7.62s
w62_order=once10171/run0/rows100000000000 job_pipeline=1
one_expansion=checked512/primary_wires512/fallback0/position_reads0 row_expansions=1
w70_fragment=v3_512/512_m13_24B m1_direct30645581/seam511 w72_carry=compact512/4268032B/no_duplicates
w73_fold=credit660000162816/workers16/spill0/list_transport
w74_fanin=fd_cache64/opens4163893/evictions4163829/hits1802129/block7680/credit503316480/depth2
chunks=369287/38403890676 raw=24185339204 contexts=512/512_text_at_calls0
journal=v4/chi-only/tail-v2/512_groups chunk_selfcheck=512/512
matched_verify=111/111 matched_convert=111/111 wall_full_s=12748 prep_s=2070.360
range_fragment_s=10677.640 wires_run_s=6766.693 vs_w69=0.9431x vs_w57=0.8082x vs_one_day=1.9298x
maxrss_kib=461723196 pss_peak_kib=461875462 load_peak=507.86`.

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
  `features-w70-w75.txt`, `default-fast-stack-guard.log`, `verification.txt`).
- Verification artifacts: `logs/verify/` (`index.sha256`, `index-size.txt`,
  `reference.sha256`, `cmp-rc.txt`, `cmp.txt`, `sha-time.txt`, `cmp-time.txt`,
  `chunk-selfcheck.txt/.time.txt/.rc`, `chi-file-sha256.txt`,
  `chi-file-sha256-check.txt`, `matched-ranges.txt`,
  `matched-w47-byte-identical.txt`, `chunk-verify-matched.txt/.rc`,
  `chunk-convert-matched.txt/.rc`, `chi_chunks_selfcheck`, `verification.txt`).
- Scripts: `scripts/` (`verify_w76.py`, `verify_chunks_w76.sh`,
  `build_metrics.py`, `verify_bundle.py`, `chi_witness_chunks_test`,
  `chi_chunks_selfcheck.cpp`, `chi_chunks_selfcheck.sha256`,
  `chi_witness_chunks_test.sha256`).
- Metrics: `metrics/metrics.json`.
- Scratch preserved for inspection: `/mnt/nvme1n1/erikg/w76/100g-default`
  (scratch 332,136,216,566 B, output 69,146,841,904 B).
