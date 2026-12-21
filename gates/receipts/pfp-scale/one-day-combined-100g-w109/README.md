# W109: fresh combined ordinary-default full 100 GB exact gate on merged main `2afa6a89`

Base: `main` `2afa6a89053b56ebb86249334ad6954773aef22f` ("receipt: W108 merged-main
pins exact; update roadmap and start combined 100GB gate"), carrying the W92
foundation `263b5896` and the merged byte-path lanes **W105** (Wires+Run batched
spans / k2-first cached ties / lazy sideband), **W106** (prep fixed-width
columns and worker-sized vocab sources), **W107** (Route resolve memo and
deterministic encode job ordering) and **W108** (tail/assembly/post-tail and
job-pipeline child-pipe optimizations). Isolated worktree; one writer; **no
push/merge**. Scope: fresh clean release build and one full ordinary-default
100 GB byte `xsa build` measurement only. No token/XSTK2/A10/A10-plan edits, no
hidden flags/env opt-ins, no alternate product path, no guard evasion, no Pile,
serving or scale work, and no 100 GB token build. Every build/run used `env -i`
with no `XSA_BUILD_*`, `PFP_*` or `ONE_EXPANSION_*` variables; the run was the
ordinary default command shape with **no flags** (`xsa build RAW --docs-map MAP
-T SCRATCH -o OUT`, no `-v`, no `--pfp`, no internal range flags, no
`--expected-sha`/`--expected-size`).

## 0. Result in one paragraph

The freshly built unconditional default `xsa build` completed the combined
100 GB gate with **`rc=0`**, exact canonical pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, size
**69,146,841,904 B**, and external **`cmp_rc=0`** against the read-only W92
reference container. Plan (`d2c1b61d…`, 50,180 B), ranges (`ranges.txt`,
58,852 B, `ff8135c1…`) and trailer (`ad23d48b…`, 2,305,821,176 B) are
**byte-identical to W92**; all **512/512 per-range `chi` files** are SHA-256
identical to the W92 recorded groups/matched hashes; all five compact columns
are byte-identical to W92; the journal is v4 / `complete` / 512 ranges /
`chi-only` / tail-v2 with 512 groups, no spool/temp/group leftovers, only
`state/m1-direct.{ckpt,dir}` in `state/`, and **512/512 contexts
`text_at_calls=0`**. W84/W91 direct final m1 streaming is active: `mode=direct`
(`deferred_ranges=0`), all 512 fragments `block_count=0`,
**30,645,581 direct + 511 seam = 30,646,092 blocks**, directory stage
490,337,472 B, peak reorder 1,813,584,633 B (≤ 4 GiB credit), and the exact
m1 CRC/directory FNV match W92. GNU wall was **2:10:39 (7,839 s; epoch delta
7,839 s)** vs W92 **8,549 s (2:22:29)** = **0.9169x (-710 s)**, W82 11,102 s
(0.7061x), W76 12,748 s (0.6149x), W69 13,517 s (0.5799x), and **1.1866x the
6,606 s one-day budget, leaving a 1,233 s (20:33) gap**. **One-day is not met
and not claimed.** Honest shared-host caveat: W109 sampled load1 first / peak /
last **11.16 / 357.14 / 20.33** vs W92 **5.86 / 281.29 / 17.28**, and total
average cores **94.08** vs W92 99.91. The merged wins are visible in the
counters and stage times: prep **1,632.807 → 1,379.624 s (0.8449x; -253.2 s)**
(parse 400.173 → 391.574, lift 384.674 → 293.005, vocab 662.121 → 518.304 with
`source_ranges=32 groups=32`, finalize 93.255 → 105.485); View **179.379 →
149.976 s**; Route build **1,730.174 → 1,836.175 s (+106.0 s under contention;
root encode 258.076 → 243.680 s, refine decode/encode slower)**; Wires+Run
session **4,271.662 → 4,123.393 s (0.9653x; -148.3 s)** with total CPU
**588,691.8 → 450,800.8 s (-23.4%)** but avg cores **142.83 → 113.26** and
`lane_occupancy` **0.9838 → 0.8763** (`order_s` 249,645.6 → 117,928.3,
`pipe_block_s` 360,119.3 → 264,372.3); post-helper tail **814.627 → 384.319 s
(0.4718x; -430.3 s)**: fold **286.412 → 193.805 s**, assembly **361.139 →
115.166 s**, chi body validation `generation_s` **90.868 → 1.966 s**, and the
two full container rehashes collapsed to **group_journal 47.715 → 0.002 s /
finish 49.862 → 0.007 s**. W108's projected 372–389 s post-tail is confirmed
at 384.3 s; however the combined wall saved 710 s rather than the earlier
projected ~0.9–1.3 ks because Route ran 106 s slower and Wires+Run wall only
improved 3.5% despite its 23.4% CPU reduction while shared-host average cores
were lower.

## 1. Fresh clean default build and identity

Clean worktree at `2afa6a89053b56ebb86249334ad6954773aef22f` (`git status
--porcelain` empty before build; the receipt directory was staged outside the
worktree until after identity capture). Isolated target `/tmp/w109-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w109-target-default \
  /usr/bin/time -v -o /tmp/w109-identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **4:50.94**
(user 525.52 s, sys 44.79 s, max RSS 3,952,960 KiB, exit 0;
`identity/build-default.time.txt`, `identity/build-default.log`). Bundle:
`/tmp/w109-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-_t9vrnus/bundle`
(`identity/bundle-path.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=2afa6a89053b56ebb86249334ad6954773aef22f dirty=false source_sha256=d617b2a80f2c5999f7542ffb26d88c45824027061a5d4c8bad656775490b54c3 bundle=928c7dc5890e27aaf3b524e1e17f99cfe42216ec8ac8e91af47256727bd3b380 stage_hash_count=12` |
| binary SHA-256 | `c6036f1e94c876110cf785005e745ee1e787b088edbc5ba8a6d9ddcddc13e3c1` |
| bundle SHA-256 (MANIFEST) | `928c7dc5890e27aaf3b524e1e17f99cfe42216ec8ac8e91af47256727bd3b380` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True`, `manifest_git {'dirty': False, 'sha': '2afa6a89…'}` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| host at build start | 256 CPUs, Mem available 828,823 MB, load `15.62 24.55 55.80` (`identity/load-before-build.txt`) |
| bound inputs before/after | raw `pile-head100.txt` 100,000,000,000 B; map manifest/seps; W92 reference 69,146,841,904 B — all size/mtime/inode **unchanged** (`identity/bound-inputs-before.txt`, `after.txt`) |

## 2. Ordinary default full 100 GB command and monitoring

Exact wrapper (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w109/100g-default` after checking free disk
(4,796,355,563,520 B available on nvme1n1 before launch):

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w109-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w109/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w109/100g-default/out/index
```

- `scripts/verify_w109.py` asserts no `XSA_BUILD_`/`PFP_`/`ONE_EXPANSION_`,
  `--pfp`, `--range-native`, `--expected-sha` or `--expected-size` in the
  command; `taskset -c 0-255` and `Cpus_allowed_list: 0-255` observed for
  `xsa` and `range_fragment` (`logs/samples.tsv`).
- Detached under `setsid nohup`, with a 60 s process/load/free sampler
  (including prep child `pfp_parse`/`pfp_lift`/`pfp_vocab` comm/RSS), a 30 s
  `smaps_rollup` PSS sampler for `range_fragment`, and a waiter: **126 arm
  samples / 96 PSS samples** (`logs/samples.tsv`, `logs/pss-samples.tsv`).
  PID table (`logs/pids-captured.txt`): wrapper 2071414, `/usr/bin/time`
  2071420, `xsa` 2071421, samplers/waiter 2071428/2071429/2071430,
  `range_fragment` 2100455. Prep children observed: `pfp_parse` 2075804,
  `pfp_lift` 2083345, `pfp_parse vocab-buckets` 2089422; assembly
  `range_fragment` 2615891.
- Concurrency: `xsa` coordinator 1 thread; prep child 32 threads (num_threads
  32 per stage); `range_fragment` 256 lanes/workers and 256 expand/order
  threads, `active_range_cap=32`, PSS sampler observed up to **896** threads
  and **64** finish children (sum child RSS peak 6,943,204 KiB).
- Inputs: raw `/mnt/nvme2n1/erikg/pile-head100.txt` 100,000,000,000 B
  (journal input SHA `de79fe96…`); map `/mnt/nvme2n1/erikg/pilemap100`
  (`seps.bin` SHA `daab7cf7…` in journal); read-only canonical reference
  `/mnt/nvme1n1/erikg/w92/100g-default/out/index` (69,146,841,904 B,
  external SHA-256 `312958d1…`, 51.96 s; `logs/verify/reference.sha256`).
- Start `2026-12-21T07:28:12Z` (epoch 1797838092) -> end
  `2026-12-21T09:38:51Z` (epoch 1797845931); waiter done
  `2026-12-21T09:39:15Z`. No PID kill was issued; no other heavy W109 job ran
  concurrently (`logs/processes-before-arm.txt`, `after.txt`).

## 3. Exact result

- `rc=0`, GNU time `Exit status: 0`; `logs/arm-time.txt`: wall **2:10:39
  (GNU 7,839 s; epoch delta 7,839 s)**; user 690,083.51 s + sys 47,390.67 s
  = **737,474.18 CPU-s (94.08 avg cores; GNU 9407%)**, max RSS
  **464,202,224 KiB (~442.7 GiB)**, sampled PSS peak **464,351,709 KiB**
  (anon 267,397,216; file 223,417,575; vm_hwm 464,357,136), prep child RSS
  peak 303,433,404 KiB; major/minor faults 95,948,335 / 1,327,988,540; FS
  inputs/outputs 1,040,887,976 / 3,559,455,600.
- External `sha256sum`: `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (`logs/verify/index.sha256`, 53.74 s); exact size **69,146,841,904 B**
  (`logs/verify/index-size.txt`).
- **External `cmp_rc=0`** against the W92 reference (`logs/verify/cmp-rc.txt`,
  empty `cmp.txt`, 26.52 s, `cmp-time.txt`); reference SHA-256 is the same pin.
- Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
  (50,180 B), ranges `ff8135c1d185cc62b5e49bab01bf5f4b93f19bb81422c9795079a2a118d2701d`
  (58,852 B) and trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) are **byte-identical to W92** (`logs/verify/plan-ranges-trailer-compare-w92.txt`);
  W57/W82 references also present and identical.
- Per-range chi parity: external SHA-256 over all **512/512** per-range `chi`
  files equals every `groups.ndjson` record and every W92 recorded hash
  (`files=512 unique=512 mismatches=0 bad=[]`; `logs/verify/chi-byte-identical-w92.txt`,
  all `byte_identical_w92=1`; total 369,287 chunks / 38,403,890,676 B, raw
  24,185,339,204 B).
- Columns: parse.u64 `0c8ee022…` (12,725,338,016 B), typemeta `6858f628…`
  (18,563,165,389 B), inverse `30ae91c2…` (12,725,338,016 B), histogram
  `d8bd9ad3…` (2,048 B), vocab `64bfd881…` (117,967,420,633 B) are
  **byte-identical to W92** (`columns_identical_to_w92` all true;
  `logs/columns.txt`).
- Output + retained work: **139,788,371,330 B** (W92 139,788,367,808 B;
  +3,522 B logs only); full scratch **301,769,648,840 B** (W92
  301,769,645,294 B; +3,546 B).

## 4. Default geometry, policy and contract evidence

Raw lines are in `logs/stages.stderr`, `logs/errors.log`,
`logs/assemble.stderr`, `logs/fold.stderr`, `logs/features-w92-w108.txt`,
`logs/source-markers-w84-w108.txt`, `logs/journal.json`, `logs/groups.ndjson`,
`logs/contexts.txt`, `logs/chunks.txt`, `logs/journal-checks.txt`,
`logs/columns.txt`, `logs/fragment-v3.txt`, `logs/direct-m1.txt`,
`logs/carries.txt`, `logs/disk-usage.txt`, `logs/verify/plan-ranges-trailer-compare-w92.txt`.

- **Default geometry / capacity** (unchanged): `RANGE_NATIVE_PLAN_CAPACITY
  workers=256 descriptors=84966237833 grant=1073741824 slots=22105725
  requested_target=100000000 capacity_target=16579293 target=16579293
  action=clamp`; `RANGE_NATIVE_POOL lanes=256 slot_cap=22104849
  total_slot_capacity=5658841344 ... posting_extent=162447153728 posting_ram=0
  grant_per_lane=1073741824 workers=256`; `RANGE_NATIVE_CAPACITY
  slots=22104849 ... budget_bytes=1073741819 workers=256`.
- **Wide-lane / paged construction / lookahead**: `PFP_WIDE_LANE_POLICY
  version=1 mode=one_thread_per_lane ... default_activation=ACTIVE`;
  `PFP_ROUTE_CONSTRUCTION phase=final magic=XRCONS01 mode=wave bands_in=1404
  bands_out=10171 team=256 frontier_reserved=6898 frontier_peak=737
  wave_peak=737 cache_pages=6 ... lexical_order=1`;
  `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128 generations=3 bin_cap=513
  ... max_children=257`; `PFP_ROUTE_PARALLEL mode=lookahead team=256
  pool=256 ... splits=2315 jobs=592640 fallback=0`.
- **Paged directory / shared immutable plan / one Route build**:
  `PFP_ROUTE_DIRECTORY phase=publish ... bands=10171 team=256 pages=159
  page_bytes=1314816 ... digest=667bf1b005d9a256`; `... phase=final ...
  plan_builds=1 plan_adopts=256 plan_jobs=10171 plan_from_bands=1 digest=667bf1b005d9a256`;
  `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=10171
  slots=22104849 publishes=1`; exactly one `RANGE_FRAG_ROUTE_BUILD builds=1
  wall_s=1836.174869 cpu_s=254994.583715 maxrss_kib=228045520` and
  `RANGE_FRAG_ROUTE_PHASES view_s=165.831556 route_s=1669.849913
  root_census_s=10.009303 root_encode_s=243.680330 refine_s=1397.343333
  refine_decode_s=548.480135 refine_encode_s=826.160975 refine_parents=2315
  refine_steps=11566 refine_splits=2315 refine_unary=0 refine_keep=0
  refined_offsets=173378553358 root_offsets=84966237833 final_bands=10171
  max_depth=555 ... workers=256 grant=1073741824 maxrss_kib=228045520
  pss_file_kib=203520284`.
- **W79/W85 mapped Route encode + adaptive rung + bounded release window**:
  `PFP_ROUTE_OCCUPANCY team=256 root_encode_lanes=256 root_encode_enc_type=128
  root_encode_cpu_s=25418.686409 root_encode_wall_s=243.680330
  root_encode_avg_cores=104.31 ... refine_decode_cpu_s=126328.066107
  refine_decode_wall_s=548.480135 refine_decode_avg_cores=230.32
  refine_encode_cpu_s=78704.719881 refine_encode_wall_s=826.160975
  refine_encode_avg_cores=95.27 refine_encode_batches=471
  refine_encode_threads_min=256 refine_waves_min=1 refine_waves_singletons=204
  refine_encode_direct=0 refine_decode_chunk_passes=2790
  refine_decode_chunk_tasks=3211566 refine_encode_stage_batches=471
  refine_encode_stage_out_peak=0 root_encode_map=1
  refine_encode_map_batches=471 refine_encode_map_out_peak=4992909080`.
- **W60 compact columns / dictionary census**: `logs/columns.txt` headers and
  sizes identical to W92; `PFP_VIEW_SCRATCH scratch_bytes=74363693677
  stride_bytes=0 input_parse_bytes=12725338016 input_vocab_bytes=117967420633`;
  `PFP_RADIX w=555 buckets=247681 ranges=10171 dictionary=2062573925
  census_bytes=625597046982 ... source=dictionary_typemeta root_offsets=84966237833
  root_census_s=10.009303 max_depth_used=555 multiword_buckets=0
  target=16579293`; `PFP_PARSE ... occurrences=3181334488 words=2062573925
  owned_offsets=84966237833 naming=msd_radix ... workers=32 root_workers=8`.
- **W106 prep/vocab (expected difference vs W92)**:
  `PFP_VOCAB_BUCKETS k=2062573925 bytes=117967420633 source_ranges=32
  target_ranges=1 source_pages=23775538 source_bytes=97384601600
  fragments=2062573925 request_spool=49501774200 payload_spool=0
  block=1048576 workers=32 groups=32` — W92 had `source_ranges=6 groups=6`
  with `source_pages=23775527 source_bytes=97384556544`; bytes/hash
  (`64bfd881…`) and `payload_spool=0` are exact. `PFP_LIFT_TIME view=8.480
  count=9.830 plan=0.000 route=79.356 sort=108.039 expand=81.132 finish=6.167
  total=293.005 waves=3 team_sum=96 expand_team_sum=67 expand_lanes_max=32
  ranges=67 slots=3074358816 workers=32`; lift slab complete/evictions/reloads
  `1/0/0`.
- **W62 single-order pipeline / one expansion**:
  `RANGE_FRAG_JOB_PIPELINE jobs=10171 ranges=512 order_calls=10171
  order_desc=84966237833 expand_rows=100000000000 rows=100000000000
  tiles=9988534 order_s=117928.300263 grid_s=217417.173189
  tile_plan_s=5560.562147 expand_s=552015.754921 sink_s=107861.003221
  scan_wall_sum=40784.496180 emit_wall_sum=116727.968861
  pool_cap=5658841344 peak_retained_slots=5654981909 boundary_probes=511
  boundary_desc=5050134714 phase_jobs=10171 phase_m11=490337464
  pipe_block_s=264372.250015 cat_wait_s=4473.179390 drain_wait_s=70481.082867
  merge_s=15.600875`; `RANGE_FRAG_OVERLAP_PHASES schedule=lpt
  stream_wall_s=3980.340827 ... lane_occupancy=0.876301 proc_cpu_s=404856.318858
  child_cpu_s=45944.448610 total_cpu_s=450800.767468 avg_cores=113.256826
  ... emit_before_all_scans=510 pending_peak=48 ready_queue_peak=16
  credit_hits=0 scan_inflight_peak=256 ready_credit=256 scan_window=256
  job_pipeline=1 order_workers=256 expand_threads=256 active_range_cap=32`;
  `RANGE_FRAG_WIRES ranges=512 runs=31381597694 fresh=426 open=85
  wires_s=4085.894129 order_calls=10171 order_desc=84966237833
  expand_rows=0 order_s=117928.300263 expand_s=0.000000`; `RANGE_FRAG_RUN
  ranges=512 lanes=256 rows=100000000000 order_calls=0 order_desc=0
  expand_rows=100000000000 order_s=0.000000 expand_s=552015.754921
  wall_s=3980.340827`; `RANGE_FRAG_SESSION_PHASES plan_s=52.173718
  wires_s=4123.393415 run_s=0.000052 session_wall_s=6020.790758`;
  `ONE_EXPANSION_GRID enabled=1 ranges=512 checked=512 fallback=0
  primary_wires=512 rows=100000000001 local_runs=31381597779
  closed_runs=31381597694 ownership=1 m11_samples_seed=490337464
  position_reads=0 cache_verify_mismatches=0 after_head=84966237833`;
  `ONE_EXPANSION_GRID_CERT ops=2589075429 after_head=2062573925
  bytes=6362668980 cpu_s=3840.725994`; `PFP_WIRES_RUN_CERT parallel=1
  threads=256 wall_s=39.779655 ops=2589075429 bytes=6362668980`;
  `PFP_WIRES_RUN_POLICY version=1 schedule=lpt lanes=256 ranges=512
  ready_credit=256 scan_window=256 cert_threads=256 stream=1 bounded_queue=1
  default_activation=ACTIVE`. One Route build and one row expansion; Run
  `order_calls=0`.
- **W105 source markers present** (`logs/source-markers-w84-w108.txt`):
  `span_batch_offsets`, `span_batch`, `visit_batched`, `exact_sort_k12`,
  `EXACT_CACHE_MAX = 8192`, `key_ready`; no hidden flag.
- **W70 fragment v3 / W84/W91 direct final m1 streaming**:
  `logs/fragment-v3.txt` and independent 512-header read: all **512/512**
  fragments `XSBFRG01` version **3**, **`block_count=0` (sum 0)**,
  `fragment_bytes=24,881,763,864`, `m11_count=490,337,464`,
  `m12_count=30,646,092`, `m13_count=862,898,581`. Direct path:
  `RANGE_FRAG_M1_DIRECT mode=direct ranges=512 runs=31381597694
  blocks=30646092 direct_blocks=30645581 seam_blocks=511
  payload_bytes=29247940928 directory_bytes=490337472 reorder_window=64
  reorder_credit=4294967296 peak_reorder_bytes=1813584633
  peak_reorder_ranges=22 deferred_ranges=0 m1_crc=3141219059
  directory_fnv=13180333119927279906`; `state/m1-direct.ckpt` **96 B**
  (`XSAM1DR1`, version 1, range_count 512, runs_total 31,381,597,694,
  block_count 30,646,092, payload 29,247,940,928, directory 490,337,472,
  direct 30,645,581, seam 511, checksum ok) + `state/m1-direct.dir`
  **490,337,472 B** (16 B/block). All 512 ranges are oversize (`retained=0`,
  `deferred=0`), so the W84 all-oversize direct path is active; the W91
  mixed deferred-mask code is present (`release_deferred` marker) and was
  validated at 10 GB in `direct-m1-mixed-w91/`, but no 100 GB mixed shape
  exists at this geometry. Assembly adoption `RANGE_FRAG_M1_ADOPT mode=direct
  ... ranges=512 runs=31381597694 blocks=30646092 direct_blocks=30645581
  seam_blocks=511 payload_bytes=29247940928 directory_bytes=490337472
  m1_crc=3141219059 directory_fnv=13180333119927279906`;
  `BOUNDARY_CONCAT_PROFILE blocks=30646092 lanes=256 queue=0
  m1_direct_blocks=30645581 m1_seam_blocks=511`;
  `BOUNDARY_ASSEMBLE_PROFILE payload_bytes=29247940928
  directory_bytes=490337472 blocks=30646092 m11=490337464 m12=30646092
  m13=862898581 chi_raw=24185339204 chi_distinct=24185339204
  chi_overlaps=0 chi_runs=512 ... ingest_block_s=0.000014 encode_sum_s=0.000000
  ... chi_generate_s=1.966389 chi_count_s=36.218552 chi_encode_s=50.030071`.
- **W72 compact carry ledger**: 512 `carries/carry.<g>` files only (8,336 B
  each, total 4,268,032 B); no `full.*`, `chi-carry`/`writer-carry`; all 512
  writer stderrs log `XSA_FINISH_ROW_CARRY out=.../full/range.<g>/scratch/writer-carry.tmp`;
  `REPAIR_LEDGER where=wires mode=compact policy=compact-chi-only ...`;
  `groups.ndjson` 512 records with exact six record keys, basis plan
  `d2c1b61d…`, no `group`/`chi_carry`.
- **W73 bounded tail-v2 fold + W108 concurrent in-memory fold**: `RANGE_FOLD_TRANSPORT
  tails=512 source=list argv_tail_paths=0 argv_bytes=331
  credit_bytes=652733819904` (argv_bytes 331 vs W92 329 is the two-character
  longer scratch path); `BALANCED_FOLD shards=512 merges=511
  rows=100000000001 acc_bytes=4252773328
  acc_sha256=534ad2831d929e519cdfbb8acbc49b52528c1f2f3ababc2269bfe7eeed1d5473
  workers_cap=16 workers_used=16 acc_heap_bytes=18916134208
  credit_bytes=652733819904 resident_peak_bytes=19318964328 spill_files=0
  spill_files_deleted=0 spill_bytes=0 spill_bytes_read=0 spill_peak_bytes=0`;
  `RANGE_FOLD tails=512 ... bytes=2305821176 contract=xsa-range-tail-v2
  credit_bytes=652733819904 workers_used=16 spill_files=0 ...`; no
  `fold.spill.*`; trailer byte-identical to W92/W57/W82; credit differs from
  W92 only through the host MemAvailable-derived grant.
- **W74 bounded chi-union + W108 parallel validation**: `XSA_CHI_CHUNK_MERGE
  fragments=512 chunks=369287 ranges=64 windows=32768 max_active=512
  max_block_bytes=7680 cursor_buffer_credit_bytes=503316480
  budget_bytes=1006632960 reader_files=512 reader_fds=64 fd_cache_max=64
  fanin_limit=64 max_tree_fanin=64 max_tree_depth=2`;
  `XSA_CHI_UNION_EXTERNAL reason=auto_raw_exceeds_grant chunk_source=grant
  fragments=512 runs=512 ranges=64 raw=24185339204 distinct=24185339204
  duplicates=0 chunk_values=7864320 generation_workers=1 generation_s=1.966389
  count_s=36.218552 encode_s=50.030071 peak_rss_kb=551792` (`generation_s`
  90.868128 → 1.966389 s = W108 parallel chunk body validation);
  `XSA_CHI_UNION_SORTED ... external=1`; `BOUNDARY_FULL_M5 fragments=512
  raw=24185339204 chi=24185339204 overlaps=0 bytes=12194502226
  union=external_sorted`; `SXI2_PASS bytes=69146841904 lite=1 members=10`.
- **W108 digest reuse**: metadata-stamped `PublishedProduct` reuse removes the
  emit-receipt and publish rehashes: `group_journal` **47.715 → 0.002 s**,
  `finish` **49.862 → 0.007 s**, while the producer container SHA-256 (`hash`,
  51.176 s vs W92 52.752 s) remains exactly checked; fallback rehash stays in
  source (`build_verified_single_output`, `FileStamp`, `verified_sha`).
- **W108 job-pipeline 512 KiB pipes**: `grow_row_pipe(chi_writer.in)` and
  `grow_row_pipe(ctx.in)` source markers present; `pipe_block_s` 360,119.3 →
  264,372.3 (−26.6%) with output/counters exact.
- **Contexts / journal / leftovers**: 512/512
  `full/range.<g>/context.stderr` contain one `SIDEBAND_TIME` and
  `text_at_calls=0`; `journal.format=xsa-range-fragment-v4`,
  `state=complete`, `ranges=512`, `writer_mode=chi-only`,
  `tail_contract=xsa-range-tail-v2`, `groups.count=512`; zero files matching
  `rows.*`, `sideband.*`, `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`,
  `*.tmp`, `*.temp`, `*.tmp-range-fragment`, `.route-dir-*`, `fold.spill.*`;
  `state/` only `m1-direct.ckpt`/`m1-direct.dir`; all range scratch dirs
  empty; no `group` artifact.

## 5. Phase timings and comparison vs W92

All timings are from `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, `logs/errors.log`, GNU time and file mtimes
(`metrics/metrics.json`).

| stage | W92 default 100 GB | W109 default 100 GB | W109/W92 |
|---|---:|---:|---:|
| GNU wall (epoch delta) | 8,549 s (2:22:29) | **7,839 s (2:10:39)** | **0.9169x (-710 s)** |
| CPU user + sys / avg cores | 854,093.53 s / 99.91 | 737,474.18 s / **94.08** | 0.8635x / lower occupancy |
| GNU max RSS / PSS peak KiB | 470,004,080 / 470,303,067 | **464,202,224 / 464,351,709** | 0.9877x / 0.9873x |
| full prep (`start -> helper`) | 1,632.807 s | **1,379.624 s** | 0.8449x (-253.2 s) |
| — parse columns | 400.173 s | 391.574 s | 0.9785x |
| — id-parse / lift / inverse | 477.258 s (lift 384.674) | 364.261 s (lift **293.005**) | 0.7632x (lift 0.7617x) |
| — vocab | 662.121 s | **518.304 s** | 0.7828x (-143.8 s) |
| — post-vocab finalize | 93.255 s | 105.485 s | 1.1311x (+12.2 s) |
| range-fragment portion | 6,916.193 s | **6,459.376 s** | 0.9339x (-456.8 s) |
| — helper run-native (`RANGE_NATIVE_SELF`) | 6,101.566 s | 6,075.057 s | 0.9957x (-26.5 s) |
| — View (`PFP_VIEW_PHASES`) | 179.379 s | 149.976 s | 0.8361x |
| — Route build (`builds=1`) | 1,730.174 s | **1,836.175 s** | 1.0613x (+106.0 s) |
| — plan phase | 38.886 s | 52.172 s | 1.3417x (+13.3 s) |
| — Wires+Run session | 4,271.662 s | **4,123.393 s** | 0.9653x (-148.3 s) |
| — overlap stream wall | 4,121.631 s | 3,980.341 s | 0.9657x |
| post-helper tail | **814.627 s** | **384.319 s** | **0.4718x (-430.3 s)** |
| — helper exit wait | 10.678 s | 12.505 s | — |
| — fold | 286.412 s | **193.805 s** | 0.6767x |
| — gap fold -> assemble | 6.070 s | 12.576 s | — |
| — assembly | 361.139 s | **115.166 s** | 0.3189x (-246.0 s) |
| — hash (producer container SHA-256) | 52.752 s | 51.176 s | 0.9701x |
| — group journal / emit receipt | 47.715 s | **0.002 s** | W108 stamp reuse |
| — finish / publish check | 49.862 s | **0.007 s** | W108 stamp reuse |
| work disk (`range-fragment`) | 70,641,525,904 B | 70,641,529,426 B | +3,522 B logs |
| output | 69,146,841,904 B | 69,146,841,904 B | exact pin |
| fragments | 24,881,763,864 B | 24,881,763,864 B | identical |
| columns total | 161,981,264,102 B | 161,981,264,102 B | identical |
| load1 first/peak/last | 5.86 / 281.29 / 17.28 | **11.16 / 357.14 / 20.33** | higher contention |

**One-day budget:** `6,606 s`; W109 wall `7,839 s` = **1.1866x**, remaining
gap **1,233 s (20:33)**. W109 vs W82 11,102 s = 0.7061x; vs W76 12,748 s =
0.6149x; vs W69 13,517 s = 0.5799x. **No one-day claim.**

**Contention caveat (honest):** W109 ran with sampled load1 first/peak/last
**11.16 / 357.14 / 20.33** vs W92 5.86 / 281.29 / 17.28 (and W82 5.71 / 273.42
/ 7.73). The peak is partly self-induced (256-thread helper), but shared-host
activity was present and average cores were lower: W109 **94.08** vs W92
99.91. Wires+Run total CPU fell 23.4% while wall fell only 3.5% and
`lane_occupancy` fell 0.9838 → 0.8763 (`avg_cores` 142.83 → 113.25); Route
build wall rose 6.1% with CPU +11.2% (254,994.6 vs 229,329.5 s). Wall/CPU
deltas are shared-host observations, not a controlled speedup measurement;
all pins, plans, ranges, trailer, chi hashes, columns, counters and output
bytes are exact and independently checked.

## 6. Disk and host

- Work disk at end (`work/range-fragment`): **70,641,529,426 B**:
  `full` 42,658,290,292 B (`chi` 38,403,890,676 B + tails + writer logs),
  `fragments` 24,881,763,864 B (v3, `block_count=0`), `wires`
  299,545,120 B, `carries` 4,268,032 B (512 × 8,336 B compact only),
  `trailer` 2,305,821,176 B, `logs` 600,483 B, `state` 490,337,568 B
  (`m1-direct.ckpt` 96 B + `m1-direct.dir` 490,337,472 B).
- Output `out/index` **69,146,841,904 B** (hardlink to scratch/index);
  retained work + output **139,788,371,330 B**; full scratch including columns
  **301,769,648,840 B**.
- Host before arm: Mem available **831,387 MB** of 1,031,835 MB; free
  `/mnt/nvme1n1` **4,796,355,563,520 B**, `/mnt/nvme2n1`
  **5,195,791,630,336 B**, load `11.16 12.71 32.80`. During arm: free
  `/mnt/nvme1n1` min sampled **4,290,720,583,680 B** -> after
  **4,494,573,166,592 B**; `/mnt/nvme2n1` min sampled **5,195,778,113,536 B**
  -> after **5,195,780,993,024 B**. After-arm load `12.96 37.03 94.68`; Mem
  available 833,084 MB; swap 8,191 MB (full before and after, untouched).
- No bound input or reference was mutated: stat before/after identical; W92
  reference was read-only for the SHA-256 and `cmp`.

## 7. Differences vs W92, findings and non-wins (reported, not hidden)

1. **W106 vocab source/groups 6 → 32**: expected worker-sized source ranges;
   `source_pages` 23,775,527 → 23,775,538 and `source_bytes` +45,056 B from the
   different source partition; output vocab bytes/hash exact, `payload_spool=0`,
   `request_spool=49,501,774,200` unchanged. Vocab stage 0.7828x (-143.8 s);
   lift 0.7617x (-91.7 s) including the fixed-width column load/store.
   Host-derived grants were lower (lift 651.6 vs 659.8 GB; vocab 652.2 vs
   660.2 GB).
2. **Route build slower (+106.0 s, 1.0613x)**: root encode improved (258.076 →
   243.680 s) but refine decode 502.676 → 548.480 s and refine encode 742.443
   → 826.161 s; Route CPU 229,329.5 → 254,994.6 s. W107 memo/ordering source
   markers are present and counters match W92 (`refine_parents=2315`,
   `refine_steps=11566`, `refine_splits=2315`, `refine_encode_batches=471`,
   `refine_decode_chunk_passes=2790`, `refine_decode_chunk_tasks=3211566`);
   the observed wall regression is reported as shared-host contention, not
   hidden.
3. **Wires+Run wall gain only 3.5% despite 23.4% CPU reduction**: order thread-s
   249,645.6 → 117,928.3, expand 621,417.3 → 552,015.8, pipe_block 360,119.3 →
   264,372.3, grid 161,580.1 → 217,417.2, sink 107,388.4 → 107,861.0, drain
   wait 52,932.5 → 70,481.1; `lane_occupancy` 0.9838 → 0.8763 and avg cores
   142.83 → 113.26 under load peak 357.14. Exact order/expansion/grid counters
   unchanged (tiles 9,988,534, order_calls 10,171, Run order 0, one expansion,
   rows 100,000,000,000).
4. **W108 tail confirmed and primary measured win**: post-helper tail 814.627 →
   384.319 s (0.4718x, −430.3 s), inside the W108 372–389 s projection. Fold
   0.6767x, assembly 0.3189x, chi body validation `generation_s` 90.868 →
   1.966 s, and the two full container rehashes removed (47.715 + 49.862 s →
   0.002 + 0.007 s). Producer container SHA-256 (51.176 s) and all exact
   artifacts remain; `ingest_block_s=0.000014`, `encode_sum_s=0`.
5. **Other timing variation**: post-vocab finalize 93.255 → 105.485 s (+12.2)
   and plan phase 38.886 → 52.172 s (+13.3); no code contract changed and
   deterministic counters are exact.
6. **Deterministic comparison vs W92**: 368 selected deterministic fields
   checked; `metrics/compare-w92.json` has `unexpected_differences: []`.
   Only expected/dynamic differences: vocab `source_ranges/groups` 6 → 32,
   host-derived grant/margin, path-length `argv_bytes` 329 → 331,
   scheduling-dependent `peak_retained_slots`, timing `root_census_s`, and
   columns path strings (bytes/sha256 identical).

## 8. What is NOT claimed / residual blockers

1. **One-day is not met**: 7,839 s = 1.1866x the 6,606 s budget, gap **1,233 s
   (20:33)**. No one-day claim is made; prior projections are not claims.
2. **Shared-host timing caveat**: load1 peak 357.14 vs W92 281.29, avg cores
   94.08 vs 99.91. Wall/CPU deltas are observations; deterministic hashes,
   counters and output bytes are exact.
3. **W91 mixed direct-m1 path not exercised at 100 GB**: all 512 ranges are
   oversize (`retained=0`, `deferred=0`), so W84 all-oversize `mode=direct` is
   active; W91 mixed code is present in source and validated at 10 GB, but no
   100 GB mixed shape exists at this geometry.
4. **No canonical chunk verify/selfcheck rerun**: W109 did not rebuild/rerun
   the W92 `chi_chunks_selfcheck` (12+ min) or matched-boundary canonical
   verify/convert; exactness is instead proven by rc=0, external pin/size,
   external `cmp_rc=0`, byte-identical plan/ranges/trailer, all 512 chi file
   SHA-256 equal to W92's recorded groups/matched hashes, all five columns
   byte-identical, and 368 deterministic fields with no unexpected diff.
5. **Scope**: no token/XSTK2/A10/A10-plan/100 GB token build, no Pile, no
   serving/scale claim beyond this measured ordinary-default byte gate; no
   push/merge; no accepted artifact modified or deleted; no PID kill issued.
6. **Remaining gap is real**: even after W105/W106/W107/W108, the ordinary
   default 100 GB wall remains above one-day. Closing 1,233 s still requires
   measured reductions (Route/Wires floors and remaining prep/tail), not
   projections or flags.

## 9. Verification, reproduce and artifacts

Run from the receipt root:

```
python3 scripts/collect_evidence_w109.py
bash scripts/verify_w109_outputs.sh
python3 scripts/build_metrics_w109.py
python3 scripts/compare_w109.py
python3 scripts/build_checks_w109.py
python3 scripts/verify_w109.py --arm /mnt/nvme1n1/erikg/w109/100g-default --receipt .
```

`logs/verification.txt`:
`W109_DEFAULT_FULL_100G_GATE_PASS identity=git2afa6a89+dirtyfalse+bundle928c7dc5+binc6036f1e
command=ordinary_default_no_private_env_flags pin=312958d1f52a4793 size=69146841904
rc=0 cmp_rc=0 geometry=groups512/workers256/lanes256 slots22104849 target16579293
wide=ACTIVE pool=team256 lookahead=L128/G3/bin513 paged=1 shared_plan=1 route_builds=1
jobs=10171 bands_in=1404 frontier_reserved=6898 frontier_peak=737 route_wall_s=1836.175
route_maxrss_kib=228045520 w85_release=mapped/window2GiB/refine_map/stage_out0
w60=compact+dictionary_typemeta columns_identical_w92=1 w68_lift_slab=complete1/evictions0/reloads0
w71_lift_expand=81.132s/expand_team_sum67/expand_lanes_max32 lift_total=293.005s
w75_vocab=payload_spool0/vocab518.304s root_census=10.009303s
w79_route=root_map1/rung128/lanes256/refine_map471/stage_out0/threads_min256
w80_view=census0.757s/root_workers8 w81_w89=tiles9988534/active_slots32/pipe512K/expand_threads256
w62_order=once10171/run0/rows100000000000 job_pipeline=1
one_expansion=checked512/primary_wires512/fallback0/position_reads0 row_expansions=1
w70_fragment=v3_512/512_m13_24B w84_w91_m1=mode_direct/direct30645581/seam511/dir490337472/block_count0
w72_carry=compact512/4268032B/no_duplicates w73_fold=credit652733819904/workers16/spill0/list_transport
w74_fanin=fd_cache64/opens4160794/evictions4160730/hits1435941/block7680/credit503316480/depth2
chunks=369287/38403890676 raw=24185339204 contexts=512/512_text_at_calls0
journal=v4/chi-only/tail-v2/512_groups wall_full_s=7839 prep_s=1379.624
range_fragment_s=6459.376 wires_run_s=4123.393 vs_w92=0.9169x vs_w82=0.7061x
vs_w76=0.6149x vs_one_day=1.1866x gap_vs_one_day_s=1233 one_day_claimed=0
maxrss_kib=464202224 pss_peak_kib=464351709 load_peak=357.14`.

- Identity: `identity/` (build log/cmd/time, version.json/stderr, xsa.sha256,
  bundle path/sha/verify, guard, git head/status, bound input snapshots, host
  snapshots).
- Run/monitor logs: `logs/` (`command.sh`, arm-time/stdout/stderr/rc,
  start/end UTC+epoch, PIDs, sampler/PSS scripts and TSV samples, waiter.log,
  load/mem/free/processes before/after, `stages.stderr`, `assemble.stderr`,
  `fold.stderr`, `errors.log`, `checkpoint.journal`, `journal.json`,
  `groups.ndjson`, `contexts.txt`, `chunks.txt`, `carries.txt`,
  `fragment-v3.txt`, `direct-m1.txt`, `columns.txt`, `journal-checks.txt`,
  `disk-usage.txt`, `features-w92-w108.txt`, `source-markers-w84-w108.txt`,
  `default-fast-stack-guard.log`, `verification.txt`).
- Verification/compare: `logs/verify/` (`index.sha256`, `index-size.txt`,
  `reference.sha256`, `cmp-rc.txt`, empty `cmp.txt`, `sha-time.txt`,
  `cmp-time.txt`, `chi-file-sha256.txt`, `chi-file-sha256-check.txt`,
  `chi-byte-identical-w92.txt`, `plan-ranges-trailer-compare-w92.txt`),
  `metrics/metrics.json`, `metrics/compare-w92.json`, `metrics/checks.json`.
- Scripts: `scripts/` (`verify_w109.py`, `verify_w109_outputs.sh`,
  `collect_evidence_w109.py`, `build_metrics_w109.py`, `compare_w109.py`,
  `build_checks_w109.py`, `verify_bundle.py`).
- Scratch preserved for inspection: `/mnt/nvme1n1/erikg/w109/100g-default`
  (scratch 301,769,648,840 B, output 69,146,841,904 B); W92 reference
  `/mnt/nvme1n1/erikg/w92/100g-default/out/index` untouched.
