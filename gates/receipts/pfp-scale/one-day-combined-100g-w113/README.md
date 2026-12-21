# W113: fresh combined ordinary-default full 100 GB exact gate on merged main `be7c7b37`

Base: `main` `be7c7b370ff98bfce2c994fdfefe2026c8726da8` ("receipt: W112 merged-main
pins exact; update roadmap and start combined 100GB gate"), carrying the W109
foundation (`ea484d4a`, pin `312958d1…`, 7,839 s) and the merged byte-path lanes
**W110** (Wires+Run GridAccum deferred witness/tie scratch, cross-group span
carry, deeper Q=8 worker row pipe, inline context sideband carry), **W111**
(Route refine reusable lookahead scratch pools and dense next-page resolve) and
**W112** (prep residual parallel vocab Phase A, raw/vocab/rank digest overlap
and fresh-receipt reuse, parallel ID packed decode, default-initialized lift
slab, parallel exact lift route, balanced lift 32 ranges/1 wave). Isolated
worktree; one writer; **no push/merge**. Scope: one fresh clean release build and
one full ordinary-default 100 GB byte `xsa build` measurement with exact
validation only. No token/XSTK2/A10/A10-plan edits, no hidden flags/env
opt-ins, no alternate product path, no guard evasion, no Pile/serving/scale
work, and no 100 GB token build. Every build/run used `env -i` with no
`XSA_BUILD_*`, `PFP_*` or `ONE_EXPANSION_*` variables; the run was the ordinary
default command shape with **no flags** (`xsa build RAW --docs-map MAP -T
SCRATCH -o OUT`, no `-v`, no `--pfp`, no `--range-native`, no `--expected-sha`,
no `--expected-size`).

## 0. Result in one paragraph

The freshly built unconditional default `xsa build` completed the combined
100 GB gate with **`rc=0`**, exact canonical pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, size
**69,146,841,904 B**, and external **`cmp_rc=0`** against both the read-only
W109 reference and the canonical W92 reference. Plan (`d2c1b61d…`, 50,180 B),
ranges (`ranges.txt`, 58,852 B, `ff8135c1…`) and trailer (`ad23d48b…`,
2,305,821,176 B) are **byte-identical to W92 and W109**; all **512/512 per-range
`chi` files** are SHA-256 identical to the W92 recorded groups/matched hashes;
all five compact columns are byte-identical to W92; the journal is v4 /
`complete` / 512 ranges / `chi-only` / tail-v2 with 512 groups, no
spool/temp/group leftovers, only `state/m1-direct.{ckpt,dir}` in `state/`, and
**512/512 contexts `text_at_calls=0`**. W84/W91 direct final m1 streaming is
active: `mode=direct` (`deferred_ranges=0`), all 512 fragments `block_count=0`,
**30,645,581 direct + 511 seam = 30,646,092 blocks**, directory stage
490,337,472 B, peak reorder 1,536,455,148 B (≤ 4 GiB credit), and the exact m1
CRC/directory FNV match W92/W109. GNU wall was **2:09:20 (7,760 s; epoch delta
7,761 s)** vs W109 **7,839 s (2:10:39)** = **0.9900x (−78 s)**, W92 8,549 s
(0.9078x, −788 s), W82 11,102 s (0.6991x), W76 12,748 s (0.6088x), W69
13,517 s (0.5742x), and **1.1748x the 6,606 s one-day budget, leaving a
1,155 s (19:15) gap**. **One-day is not met and not claimed.** The merged wins
are visible in the deterministic counters and stage times: prep **1,379.624 →
988.663 s (0.7166x; −391.0 s)** (parse 391.574 → 353.937, id/lift/inverse
364.261 → 201.380 with lift **293.005 → 145.789 s** at 32 ranges/1 wave, vocab
518.304 → 336.476, finalize 105.485 → 96.870), View **149.976 → 155.672 s**,
Route build **1,836.175 → 1,631.501 s (0.8885x; −204.7 s)** (refine decode
548.480 → 504.295, refine encode 826.161 → 667.791, Route CPU 254,994.6 →
189,202.8 s, −25.8%), and Wires+Run CPU **450,800.8 → 398,794.1 s (−11.5%)**
with W110 `run_position_reads` **32,176,741,158 → 57,488** and `grid_s`
217,417.2 → 163,244.8 s; however the combined wall saved only 78 s because
Wires+Run ran **4,123.393 → 4,619.210 s (+495.8 s; stream 3,980.341 →
4,495.681 s)** under heavier shared-host load (load1 first/peak/last
**42.25/303.38/89.22** vs W109 **11.16/357.14/20.33**; total average cores
**79.58** vs W109 94.08; Wires+Run occupancy **0.760** vs 0.876), and assembly
ran 115.166 → 153.074 s. All deterministic fields and exact artifacts match;
364 deterministic fields were checked against W92 and W109 with **zero
unexpected differences**.

## 1. Fresh clean default build and identity

Clean worktree at `be7c7b370ff98bfce2c994fdfefe2026c8726da8` (`git status
--porcelain --untracked-files=no` empty before build; the receipt directory was
staged outside the worktree until after identity capture). Isolated target
`/tmp/w113-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w113-target-default \
  /usr/bin/time -v -o /tmp/w113-receipt/identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **5:30.28**
(user 572.33 s, sys 44.65 s, max RSS 3,668,764 KiB, exit 0;
`identity/build-default.time.txt`, `identity/build-default.log`). Bundle:
`/tmp/w113-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-g54qohq5/bundle`
(`identity/bundle-path.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=be7c7b370ff98bfce2c994fdfefe2026c8726da8 dirty=false source_sha256=5206f0b0d5d4f18a862fbd1649b7d792213ef7ba6ddd2cac72655e9e7493ad62 bundle=e30cfff53b173e5e85c8a1f92c4385cf4d35cbad06b870e1c22b2d36cc648174 stage_hash_count=12` |
| binary SHA-256 | `7bdb2990ef5ca5fd9b6e2947cd6e73ada1d8f9d5d4d800ae8e1afe5c28861efc` |
| bundle SHA-256 (MANIFEST) | `e30cfff53b173e5e85c8a1f92c4385cf4d35cbad06b870e1c22b2d36cc648174` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True`, `manifest_git {'dirty': False, 'sha': 'be7c7b37…'}` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| host at build start | 256 CPUs, Mem available 803,627 MB, load `48.45 54.75 86.16` (`identity/load-before-build.txt`) |
| bound inputs before/after | raw `pile-head100.txt` 100,000,000,000 B; map manifest/seps; W109 reference 69,146,841,904 B; W92 reference 69,146,841,904 B — all size/mtime/inode **unchanged** (`identity/bound-inputs-before.txt`, `after.txt`) |

## 2. Ordinary default full 100 GB command and monitoring

Exact wrapper (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w113/100g-default` after checking free disk
(4,038,180,052,992 B available on nvme1n1 before launch):

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w113-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w113/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w113/100g-default/out/index
```

- `scripts/verify_w113.py` asserts no `XSA_BUILD_`/`PFP_`/`ONE_EXPANSION_`,
  `--pfp`, `--range-native`, `--expected-sha` or `--expected-size` in the
  command; `taskset -c 0-255` and `Cpus_allowed_list: 0-255` observed for
  `xsa` and `range_fragment` (`logs/samples.tsv`).
- Detached under `setsid nohup`, with a 60 s process/load/free sampler
  (including prep child `pfp_parse`/`pfp_lift` comm/RSS), a 30 s
  `smaps_rollup` PSS sampler for `range_fragment`, and a waiter: **125 arm
  samples / 101 PSS samples** (`logs/samples.tsv`, `logs/pss-samples.tsv`).
  PID table (`logs/pids-captured.txt`): wrapper 1617605, `/usr/bin/time`
  1617611, `xsa` 1617612, samplers/waiter 1624533/1624535/1624536,
  `range_fragment` 1849013. Prep children observed: `pfp_parse`
  (parse-work and vocab-buckets) and `pfp_lift`; assembly/fold processes
  observed after helper exit.
- Concurrency: `xsa` coordinator 1–2 threads; prep child 32 threads
  (`num_threads 32` per stage); `range_fragment` 256 lanes/workers and 256
  expand/order threads, `active_range_cap=32`, PSS sampler observed up to
  **896** threads and **64** finish children (sum child RSS peak 7,313,376
  KiB).
- Inputs: raw `/mnt/nvme2n1/erikg/pile-head100.txt` 100,000,000,000 B
  (journal input SHA `de79fe96…`); map `/mnt/nvme2n1/erikg/pilemap100`
  (`seps.bin` SHA `daab7cf7…` in journal); read-only canonical references
  `/mnt/nvme1n1/erikg/w109/100g-default/out/index` and
  `/mnt/nvme1n1/erikg/w92/100g-default/out/index` (both 69,146,841,904 B,
  external SHA-256 `312958d1…`; `logs/verify/reference.sha256`,
  `reference-w92.sha256`).
- Start `2026-12-21T17:23:18Z` (epoch 1797873798) -> end
  `2026-12-21T19:32:39Z` (epoch 1797881559); waiter done
  `2026-12-21T19:32:54Z`. No PID kill was issued; no other W113 job ran
  concurrently (`logs/processes-before-arm.txt`, `after.txt`).

## 3. Exact result

- `rc=0`, GNU time `Exit status: 0`; `logs/arm-time.txt`: wall **2:09:20
  (GNU 7,760 s; epoch delta 7,761 s)**; user 575,225.04 s + sys 42,407.67 s
  = **617,632.71 CPU-s (79.58 avg cores; GNU 7958%)**, max RSS
  **463,329,628 KiB (~441.9 GiB)**, sampled PSS peak **463,658,367 KiB**
  (anon peak 268,894,084; file peak 222,015,131; vm_hwm 463,659,064), prep
  child RSS peak 299,247,176 KiB; major/minor faults 99,146,409 /
  1,160,266,581; FS inputs/outputs 1,093,421,864 / 3,621,503,976.
- External `sha256sum`: `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (`logs/verify/index.sha256`, 52.76 s); exact size **69,146,841,904 B**
  (`logs/verify/index-size.txt`).
- **External `cmp_rc=0`** against the W109 reference (`logs/verify/cmp-rc.txt`,
  empty `cmp.txt`, 20.01 s) and against the W92 reference
  (`logs/verify/cmp-w92-rc.txt`, empty `cmp-w92.txt`, 21.94 s); both reference
  SHA-256 outputs are the same pin.
- Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
  (50,180 B), ranges `ff8135c1d185cc62b5e49bab01bf5f4b93f19bb81422c9795079a2a118d2701d`
  (58,852 B) and trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) are **byte-identical to W92 and W109**
  (`logs/verify/plan-ranges-trailer-compare-w92.txt`); W57/W82 references also
  compared in `scripts/verify_w113.py`.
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
- Output + retained work: **139,788,371,610 B** (W109 139,788,371,330 B;
  +280 B logs only); full scratch **301,769,648,139 B** (W109
  301,769,648,840 B; −701 B).

## 4. Default geometry, policy and contract evidence

Raw lines are in `logs/stages.stderr`, `logs/errors.log`,
`logs/assemble.stderr`, `logs/fold.stderr`, `logs/features-w92-w108.txt`,
`logs/source-markers-w84-w113.txt`, `logs/journal.json`, `logs/groups.ndjson`,
`logs/contexts.txt`, `logs/chunks.txt`, `logs/journal-checks.txt`,
`logs/columns.txt`, `logs/fragment-v3.txt`, `logs/direct-m1.txt`,
`logs/carries.txt`, `logs/disk-usage.txt`,
`logs/verify/plan-ranges-trailer-compare-w92.txt`.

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
  parents=1653 passes=1653 stops=475 open_windows=3 gen_fallbacks=207
  digit_fallbacks=1175 extra_decodes=475 max_children=257`;
  `PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256
  credit_budget_min=1017637968 credit_configured=1017637968
  credit_peak=472330240 waves=210 max_wave=730 window=8 windows=471
  max_window=8 ... splits=2315 jobs=592640 fallback=0`.
- **Paged directory / shared immutable plan / one Route build**:
  `PFP_ROUTE_DIRECTORY phase=publish ... bands=10171 team=256 pages=159
  page_bytes=1314816 ... digest=667bf1b005d9a256`; `... phase=final ...
  plan_builds=1 plan_adopts=256 plan_jobs=10171 plan_from_bands=1
  digest=667bf1b005d9a256`; `RANGE_NATIVE_SHARED_PLAN mode=immutable
  source=fit_only_bands jobs=10171 slots=22104849 publishes=1`; exactly one
  `RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=1631.500781 cpu_s=189202.784144
  maxrss_kib=228059688` and `RANGE_FRAG_ROUTE_PHASES view_s=163.438946
  route_s=1465.398688 root_census_s=5.086957 root_encode_s=260.804435
  refine_s=1190.625228 refine_decode_s=504.295151 refine_encode_s=667.790850
  refine_parents=2315 refine_steps=11566 refine_splits=2315 refine_unary=0
  refine_keep=0 refined_offsets=173378553358 root_offsets=84966237833
  final_bands=10171 max_depth=555 ... workers=256 grant=1073741824
  maxrss_kib=228059688 pss_file_kib=219111796`.
- **W111 Route refine (expected new source, exact counters)**:
  `PFP_ROUTE_OCCUPANCY team=256 root_encode_lanes=256
  root_encode_enc_type=128 root_encode_cpu_s=24624.651023
  root_encode_wall_s=260.804435 root_encode_avg_cores=94.42 ...
  refine_decode_cpu_s=87771.989295 refine_decode_wall_s=504.295151
  refine_decode_avg_cores=174.05 refine_encode_cpu_s=53155.853331
  refine_encode_wall_s=667.790850 refine_encode_avg_cores=79.60 ...
  refine_encode_batches=471 refine_encode_threads_min=256
  refine_waves_min=1 refine_waves_singletons=204 refine_encode_direct=0
  refine_decode_chunk_passes=2790 refine_decode_chunk_tasks=3211566
  refine_encode_stage_batches=471 refine_encode_stage_out_peak=0
  root_encode_map=1 refine_encode_map_batches=471
  refine_encode_map_out_peak=4992909080` — passes/tasks/batches/splits and
  geometry identical to W109/W92; `look_lane_pool`/`look_task_pool` +
  `reset(U leff)` and dense `pages.extra_page` source markers present
  (`logs/source-markers-w84-w113.txt`).
- **W112 prep residual (expected new geometry, exact artifacts)**:
  `PFP_PARSE ... occurrences=3181334488 words=2062573925
  owned_offsets=84966237833 ... workers=32 root_workers=8`;
  `PFP_ID_PARSE` two passes (32 workers, root_workers=8) with phase sums
  10.568657 / 0.250952 s; `PFP_LIFT_TIME view=9.790 count=11.123 plan=0.000
  route=16.675 sort=65.670 expand=34.078 finish=8.452 total=145.789 waves=1
  team_sum=32 expand_team_sum=32 expand_lanes_max=32 ranges=32
  slots=3074358816 extent=3074358816 workers=32` (single `PFP_LIFT_LANES`
  wave line, 32 ranges, expand_lanes/expand_team 32);
  `PFP_LIFT ... ranges=32 ... shared_groups=16270772 ranks=3181334488
  posting_bytes=49189741056 array_bound=116139485744
  lower_resident_bytes=12725338016 slab_pages=6213544
  slab_pages_needed=6213544 slab_complete=1 slab_evictions=0
  slab_reloads=0` (shared_groups/posting_bytes/slab exact; `array_bound`
  includes the W112 `route_buf=min(64 MiB, memory/16)` pricing);
  `PFP_VOCAB_BUCKETS k=2062573925 bytes=117967420633 source_ranges=32
  target_ranges=1 source_pages=23775534 source_bytes=97384585216
  fragments=2062573925 request_spool=49501774200 payload_spool=0
  block=1048576 workers=32 groups=32`; vocab `PFP_VOCAB ... sha=64bfd881…`
  exact. Source markers present for parallel chunked Phase A (`chunk_occ`,
  `chunk_payload`, `source_counts`), raw digest thread overlap
  (`raw_hash = Some(std::thread::spawn`, `corpus_sha_pre`), fresh receipt
  digest reuse (`journal.adopt(&leaf`, `fresh=rank_tape`), parallel ID decode
  (`make_unique_for_overwrite<U[]>`), default-init slab, parallel
  `view.offsets_range` route and balanced `per_wave` ranges.
- **W60 compact columns / dictionary census**: `logs/columns.txt` headers and
  sizes identical to W92; `PFP_VIEW_SCRATCH scratch_bytes=74363693677
  stride_bytes=0 input_parse_bytes=12725338016
  input_vocab_bytes=117967420633`; `PFP_VIEW_PHASES ... census_s=3.830946
  scatter_s=58.038005 plcp_s=91.680855 rmq_s=1.806153 total_s=155.672336`;
  `PFP_RADIX w=555 buckets=247681 ranges=10171 ... dictionary=2062573925
  census_bytes=625597046982 ... source=dictionary_typemeta
  root_offsets=84966237833 root_census_s=5.086957 max_depth_used=555
  multiword_buckets=0 target=16579293`.
- **W110 Wires+Run GridAccum/seam/sink/occupancy**: `ONE_EXPANSION_GRID
  enabled=1 ranges=512 checked=512 fallback=0 primary_wires=512 exact_jobs=0
  exact_desc=0 exact_mass=0 rows=100000000001 local_runs=31381597779
  closed_runs=31381597694 ownership=1 m11_samples_seed=490337464
  view_ops=30535786393 position_reads=0 ... order_cached=82903663908
  order_monotonic_checks=84966227662 run_seam_calls=65001279634
  run_position_reads=57488 ... sweep_witness_raises=32176699981
  grid_cpu_s=163244.809545 cert_ops=2589075429 cert_bytes=6362668980
  cert_cpu_s=2792.175565`. W110 reduced `run_position_reads` from
  32,176,741,158 (W109) to **57,488** while preserving
  `sweep_witness_raises=32176699981`, `closed_runs`, `local_runs`,
  `order_cached`, `view_ops`, `span` and `heap_ops`; `PFP_WIRES_RUN_CERT
  parallel=1 threads=256 ... ops=2589075429 bytes=6362668980`.
  `RANGE_FRAG_JOB_PIPELINE jobs=10171 ranges=512 order_calls=10171
  order_desc=84966237833 expand_rows=100000000000 rows=100000000000
  tiles=9988534 order_s=129832.015710 grid_s=163244.809545
  tile_plan_s=5064.687610 expand_s=576853.661210 sink_s=125583.575139
  scan_wall_sum=37589.776131 emit_wall_sum=135483.808421
  pool_cap=5658841344 peak_retained_slots=5653518924 boundary_probes=511
  boundary_desc=5050134714 phase_jobs=10171 phase_m11=490337464
  pipe_block_s=242202.994248 cat_wait_s=6488.788757
  drain_wait_s=81622.071981 merge_s=30.447645`; `RANGE_FRAG_OVERLAP_PHASES
  schedule=lpt stream_wall_s=4495.681416 ... lane_occupancy=0.760274
  proc_cpu_s=351876.553113 child_cpu_s=46917.557323
  total_cpu_s=398794.110436 avg_cores=88.706043 ...
  emit_before_all_scans=508 pending_peak=47 ready_queue_peak=15
  credit_hits=0 scan_inflight_peak=256 ready_credit=256 scan_window=256
  job_pipeline=1 order_workers=256 expand_threads=256
  active_range_cap=32`; `RANGE_FRAG_WIRES ranges=512
  runs=31381597694 fresh=426 open=85 wires_s=4582.846635 ... order_calls=10171
  order_desc=84966237833 ...`; `RANGE_FRAG_RUN ranges=512 lanes=256
  rows=100000000000 order_calls=0 order_desc=0 expand_rows=100000000000
  order_s=0.000000 expand_s=576853.661210 wall_s=4495.681416`;
  `RANGE_FRAG_SESSION_PHASES plan_s=42.748416 wires_s=4619.209692
  run_s=0.000030 session_wall_s=6299.778966`. W110 source markers:
  `defer_witness`, `WitnessRef`, `carry_next`, `next_key`, `known + 16`,
  `static constexpr U Q = 8`, fixed-width `xsacol` column loads, inline
  context sideband carry, m20 row-frame LCP hint. `active_range_cap` stays 32
  (the 32→64 experiment was rejected in W110).
- **W62 single-order pipeline / one expansion**: `RANGE_FRAG_RUN order_calls=0`;
  `ONE_EXPANSION_GRID ... rows=100000000001 ... ownership=1`; exactly one row
  expansion (`wires.expand_rows=0`, `run.expand_rows=100000000000`);
  `ONE_EXPANSION_GRID_CERT ops=2589075429 after_head=2062573925
  bytes=6362668980`; `PFP_WIRES_RUN_POLICY version=1 schedule=lpt lanes=256
  ranges=512 ready_credit=256 scan_window=256 cert_threads=256 stream=1
  bounded_queue=1 default_activation=ACTIVE`; 512
  `ONE_EXPANSION_WRITER`/`ONE_EXPANSION_CHUNK_MERGE` records with totals
  events=31,381,597,694, ordinary=24,185,279,296, deferred=59,905, finish=3,
  total=24,185,339,204.
- **W70 fragment v3 / W84/W91 direct final m1 streaming**: `logs/fragment-v3.txt`
  and independent 512-header read: all **512/512** fragments `XSBFRG01` version
  **3**, **`block_count=0` (sum 0)**, `fragment_bytes=24,881,763,864`,
  `m11_count=490,337,464`, `m12_count=30,646,092`, `m13_count=862,898,581`.
  Direct path: `RANGE_FRAG_M1_DIRECT mode=direct ranges=512
  runs=31381597694 blocks=30646092 direct_blocks=30645581 seam_blocks=511
  payload_bytes=29247940928 directory_bytes=490337472 reorder_window=64
  reorder_credit=4294967296 peak_reorder_bytes=1536455148
  peak_reorder_ranges=18 deferred_ranges=0 m1_crc=3141219059
  directory_fnv=13180333119927279906`; `state/m1-direct.ckpt` **96 B**
  (`XSAM1DR1`, version 1, range_count 512, runs_total 31,381,597,694,
  block_count 30,646,092, payload 29,247,940,928, directory 490,337,472,
  direct 30,645,581, seam 511, checksum ok) + `state/m1-direct.dir`
  **490,337,472 B** (16 B/block); `RANGE_FRAG_M1_ADOPT mode=direct
  ... m1_crc=3141219059 directory_fnv=13180333119927279906`;
  `BOUNDARY_CONCAT_PROFILE blocks=30646092 lanes=256 queue=0
  m1_direct_blocks=30645581 m1_seam_blocks=511`;
  `BOUNDARY_ASSEMBLE_PROFILE payload_bytes=29247940928
  directory_bytes=490337472 blocks=30646092 m11=490337464 m12=30646092
  m13=862898581 chi_raw=24185339204 chi_distinct=24185339204
  chi_overlaps=0 chi_runs=512 ... ingest_block_s=0.000016
  encode_sum_s=0.000000 ... chi_generate_s=2.055018 chi_count_s=53.075319
  chi_encode_s=69.545635`.
- **W72 compact carry ledger**: 512 `carries/carry.<g>` files only (8,336 B
  each, total 4,268,032 B); no `full.*`, `chi-carry`/`writer-carry`; all 512
  writer stderrs log `XSA_FINISH_ROW_CARRY out=.../full/range.<g>/scratch/writer-carry.tmp`;
  `REPAIR_LEDGER where=wires mode=compact policy=compact-chi-only ...
  repairs=88726 max_local=240 ... digest=889885cd75a7d976`; `groups.ndjson`
  512 records with exact six record keys, basis plan `d2c1b61d…`, no
  `group`/`chi_carry`.
- **W73 bounded tail-v2 fold + W108 concurrent in-memory fold**:
  `RANGE_FOLD_TRANSPORT tails=512 source=list argv_tail_paths=0
  argv_bytes=331 credit_bytes=651335801856`; `BALANCED_FOLD shards=512
  merges=511 rows=100000000001 acc_bytes=4252773328
  acc_sha256=534ad2831d929e519cdfbb8acbc49b52528c1f2f3ababc2269bfe7eeed1d5473
  workers_cap=16 workers_used=16 acc_heap_bytes=18916134208
  credit_bytes=651335801856 resident_peak_bytes=19318964328 spill_files=0
  spill_files_deleted=0 spill_bytes=0 spill_bytes_read=0 spill_peak_bytes=0`;
  `RANGE_FOLD tails=512 ... bytes=2305821176 contract=xsa-range-tail-v2
  credit_bytes=651335801856 workers_used=16 spill_files=0 ...`; no
  `fold.spill.*`; trailer byte-identical to W92/W109.
- **W74 bounded chi-union + W108 parallel validation**: `XSA_CHI_CHUNK_MERGE
  fragments=512 chunks=369287 ranges=64 windows=32768 max_active=512
  max_block_bytes=7680 cursor_buffer_credit_bytes=503316480
  budget_bytes=1006632960 reader_files=512 reader_fds=64 fd_cache_max=64
  fd_cache_opens=4180869 fd_cache_evictions=4180805 fd_cache_hits=1415866
  fanin_limit=64 max_tree_fanin=64 max_tree_depth=2`;
  `XSA_CHI_UNION_EXTERNAL reason=auto_raw_exceeds_grant chunk_source=grant
  fragments=512 runs=512 ranges=64 raw=24185339204 distinct=24185339204
  duplicates=0 chunk_values=7864320 generation_workers=1 generation_s=2.055018
  count_s=53.075319 encode_s=69.545635 peak_rss_kb=562748`;
  `XSA_CHI_UNION_SORTED ... external=1`; `BOUNDARY_FULL_M5 fragments=512
  raw=24185339204 chi=24185339204 overlaps=0 bytes=12194502226
  union=external_sorted`; `SXI2_PASS bytes=69146841904 lite=1 members=10`.
- **W108 digest reuse**: metadata-stamped `PublishedProduct` reuse removes the
  emit-receipt and publish rehashes: `group_journal` **0.002 s**, `finish`
  **0.006 s**, while the producer container SHA-256 (`hash`, 55.970 s) remains
  exactly checked; fallback rehash stays in source (`build_verified_single_output`,
  `FileStamp`, `verified_sha`).
- **W108 job-pipeline 512 KiB pipes**: `grow_row_pipe(chi_writer.in)` and
  `grow_row_pipe(ctx.in)` source markers present; `pipe_block_s` 242,203.0
  thread-s with exact output/counters; W110 raised the worker row pipe Q to 8
  packets source marker `static constexpr U Q = 8`.
- **Contexts / journal / leftovers**: 512/512
  `full/range.<g>/context.stderr` contain one `SIDEBAND_TIME` and
  `text_at_calls=0`; `journal.format=xsa-range-fragment-v4`,
  `state=complete`, `ranges=512`, `writer_mode=chi-only`,
  `tail_contract=xsa-range-tail-v2`, `groups.count=512`; zero files matching
  `rows.*`, `sideband.*`, `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`,
  `*.tmp`, `*.temp`, `*.tmp-range-fragment`, `.route-dir-*`, `fold.spill.*`;
  `state/` only `m1-direct.ckpt`/`m1-direct.dir`; all range scratch dirs
  empty; no `group` artifact.

## 5. Phase timings and comparison vs W109 / W92

All timings are from `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, `logs/errors.log`, GNU time and file mtimes
(`metrics/metrics.json`, `metrics/compare-w109.json`).

| stage | W92 default 100 GB | W109 default 100 GB | W113 default 100 GB | W113/W109 |
|---|---:|---:|---:|---:|
| GNU wall (epoch delta) | 8,549 s (2:22:29) | 7,839 s (2:10:39) | **7,761 s (2:09:20 GNU; 2:09:21 epoch)** | **0.9900x (−78 s)** |
| CPU user + sys / avg cores | 854,093.53 s / 99.91 | 737,474.18 s / 94.08 | **617,632.71 s / 79.58** | 0.8375x / lower occupancy |
| GNU max RSS / PSS peak KiB | 470,004,080 / 470,303,067 | 464,202,224 / 464,351,709 | **463,329,628 / 463,658,367** | 0.9981x / 0.9985x |
| full prep (`start -> helper`) | 1,632.807 s | 1,379.624 s | **988.663 s** | **0.7166x (−391.0 s)** |
| — parse columns | 400.173 s | 391.574 s | **353.937 s** | 0.9039x (−37.6 s) |
| — id-parse / lift / inverse | 477.258 s (lift 384.674) | 364.261 s (lift 293.005) | **201.380 s (lift 145.789)** | 0.5528x (lift 0.4976x) |
| — vocab | 662.121 s | 518.304 s | **336.476 s** | **0.6492x (−181.8 s)** |
| — post-vocab finalize | 93.255 s | 105.485 s | **96.870 s** | 0.9183x (−8.6 s) |
| range-fragment portion | 6,916.193 s | 6,459.376 s | **6,772.337 s** | 1.0485x (+313.0 s) |
| — helper run-native (`RANGE_NATIVE_SELF`) | 6,101.566 s | 6,075.057 s | **6,347.614 s** | 1.0449x (+272.6 s) |
| — View (`PFP_VIEW_PHASES`) | 179.379 s | 149.976 s | **155.672 s** | 1.0380x (+5.7 s) |
| — Route build (`builds=1`) | 1,730.174 s | 1,836.175 s | **1,631.501 s** | **0.8885x (−204.7 s)** |
| — plan phase | 38.886 s | 52.172 s | **42.746 s** | 0.8193x (−9.4 s) |
| — Wires+Run session | 4,271.662 s | 4,123.393 s | **4,619.210 s** | **1.1202x (+495.8 s)** |
| — overlap stream wall | 4,121.631 s | 3,980.341 s | **4,495.681 s** | 1.1295x (+515.3 s) |
| post-helper tail | **814.627 s** | **384.319 s** | **424.723 s** | 1.1051x (+40.4 s) |
| — helper exit wait | 10.678 s | 12.505 s | 14.924 s | — |
| — fold | 286.412 s | 193.805 s | **192.267 s** | 0.9921x (−1.5 s) |
| — gap fold -> assemble | 6.070 s | 12.576 s | 8.524 s | — |
| — assembly | 361.139 s | 115.166 s | **153.074 s** | 1.3292x (+37.9 s) |
| — hash (producer container SHA-256) | 52.752 s | 51.176 s | **55.970 s** | 1.0937x (+4.8 s) |
| — group journal / emit receipt | 47.715 s | 0.002 s | **0.002 s** | W108 stamp reuse |
| — finish / publish check | 49.862 s | 0.007 s | **0.006 s** | W108 stamp reuse |
| work disk (`range-fragment`) | 70,641,525,904 B | 70,641,529,426 B | **70,641,529,706 B** | +280 B logs |
| output | 69,146,841,904 B | 69,146,841,904 B | **69,146,841,904 B** | exact pin |
| fragments | 24,881,763,864 B | 24,881,763,864 B | **24,881,763,864 B** | identical |
| columns total | 161,981,264,102 B | 161,981,264,102 B | **161,981,264,102 B** | identical |
| load1 first/peak/last | 5.86 / 281.29 / 17.28 | 11.16 / 357.14 / 20.33 | **42.25 / 303.38 / 89.22** | heavier first/last |

**One-day budget:** `6,606 s`; W113 wall `7,761 s` = **1.1748x**, remaining
gap **1,155 s (19:15)**. W113 vs W109 7,839 s = 0.9900x (−78 s), vs W92
8,549 s = 0.9078x, vs W82 11,102 s = 0.6991x, vs W76 12,748 s = 0.6088x, vs
W69 13,517 s = 0.5742x. **No one-day claim.**

**Merged-lane effect summary (measured):**

- **W112 prep (largest measured win):** prep 1,379.624 → **988.663 s**
  (−391.0 s, 0.7166x), matching the W112 projection (~951–996 s). Lift
  internal 293.005 → 145.789 s (route 79.356 → 16.675, sort 108.039 → 65.670,
  expand 81.132 → 34.078; 67 ranges/3 waves → 32 ranges/1 wave, team_sum
  96 → 32). Vocab 518.304 → 336.476 s; parse columns 391.574 → 353.937 s
  (raw digest overlap); post-vocab finalize 105.485 → 96.870 s (fresh receipt
  digest reuse). All deterministic prep counters and columns exact.
- **W111 Route refine:** Route build 1,836.175 → **1,631.501 s**
  (0.8885x, −204.7 s; beyond the W111 1,700–1,760 s projection); refine
  decode 548.480 → 504.295 s, refine encode 826.161 → 667.791 s, Route CPU
  254,994.6 → 189,202.8 s (−25.8%); root encode 243.680 → 260.804 s. All
  refine counters/geometry exact (`refine_parents=2315`, `refine_steps=11566`,
  `refine_decode_chunk_passes=2790`, `refine_decode_chunk_tasks=3211566`,
  `refine_encode_batches=471`, `refine_waves_singletons=204`).
- **W110 Wires+Run:** CPU fell 450,800.8 → **398,794.1 s (−11.5%)** (grid_s
  217,417.2 → 163,244.8, pipe_block_s 264,372.3 → 242,203.0, scan_wall_sum
  40,784.5 → 37,589.8), and the deferred-witness sweep measured
  `run_position_reads` **32,176,741,158 → 57,488** with
  `sweep_witness_raises=32176699981` and every grid/order/expansion semantic
  counter exact. However Wires+Run wall **regressed** 4,123.393 →
  4,619.210 s (+495.8 s; stream +515.3 s) because the shared host delivered
  lower occupancy: `avg_cores` in the overlap phase **113.26 → 88.71**,
  `lane_occupancy` **0.8763 → 0.7603**, `order_s` 117,928 → 129,832,
  `emit_wall_sum` 116,728 → 135,484, `sink_s` 107,861 → 125,584,
  `drain_wait_s` 70,481 → 81,622. This is the dominant reason the combined
  wall saved only 78 s rather than the ~0.4–0.6 ks projected by summing lane
  projections.
- **Tail:** fold 193.805 → 192.267 s (credit 651,335,801,856 host-derived);
  assembly 115.166 → 153.074 s (chi generation 2.055 s, count 53.075 s,
  encode 69.546 s vs W109 36.219/50.030); hash 51.176 → 55.970 s; post-tail
  384.319 → 424.723 s (+40.4 s).

**Contention caveat (honest):** W113 ran with sampled load1 first/peak/last
**42.25 / 303.38 / 89.22** vs W109 **11.16 / 357.14 / 20.33** (and W92
5.86 / 281.29 / 17.28). Total average cores **79.58** vs W109 94.08 and W92
99.91. Host shared jobs (unrelated) were visible in `processes-before-arm.txt`
and the load samples; no W113 controllable job ran concurrently. Wall/CPU
deltas are shared-host observations, not a controlled speedup measurement;
all pins, plans, ranges, trailer, chi hashes, columns, counters and output
bytes are exact and independently checked.

## 6. Disk and host

- Work disk at end (`work/range-fragment`): **70,641,529,706 B**:
  `full` 42,658,290,559 B (`chi` 38,403,890,676 B + tails + writer logs),
  `fragments` 24,881,763,864 B (v3, `block_count=0`), `wires`
  299,545,120 B, `carries` 4,268,032 B (512 × 8,336 B compact only),
  `trailer` 2,305,821,176 B, `logs` 600,496 B, `state` 490,337,568 B
  (`m1-direct.ckpt` 96 B + `m1-direct.dir` 490,337,472 B).
- Output `out/index` **69,146,841,904 B** (hardlink to scratch index);
  retained work + output **139,788,371,610 B**; full scratch including columns
  **301,769,648,139 B**.
- Host before arm: Mem available **822,147 MB** of 1,031,835 MB; free
  `/mnt/nvme1n1` **4,040,408,469,504 B**, `/mnt/nvme2n1`
  **5,195,734,249,472 B**, load `42.25 45.53 72.31`. During arm: free
  `/mnt/nvme1n1` min sampled **3,541,001,523,200 B** (after **3,738,624,405,504 B**
  in `free-after-arm.txt`, last sample 3,738,624,176,128 B); `/mnt/nvme2n1` min
  sampled **5,195,713,445,888 B** (after **5,195,716,997,120 B**). After-arm
  load `89.22 111.26 147.36`; Mem available **787,683 MB**; swap 8,191 MB (full
  before and after, untouched; no W113 swap use).

## 7. Differences vs W92/W109, findings and non-wins (reported, not hidden)

1. **Prep W112 win is real and measured**: prep 988.663 s vs W109 1,379.624 s
   (0.7166x, −391.0 s) and vs W92 1,632.807 s (0.6055x, −644.1 s). The W112
   projection (~951–996 s) is confirmed inside its range. The only
   deterministic prep counter changes are the documented W112 balanced lift
   geometry (ranges 67 → 32, waves 3 → 1, team_sum 96 → 32, expand_team_sum
   67 → 32, one lane line; `shared_groups=16270772` exact), the W112 lift
   memory formula `array_bound` 116,072,376,880 → 116,139,485,744, and vocab
   source page/byte accounting 23,775,538/97,384,601,600 →
   23,775,534/97,384,585,216 (k/bytes/sha/request_spool exact); all outputs,
   columns, plan/ranges/trailer and chi hashes exact.
2. **Route W111 win is real and measured**: Route build 1,631.501 s vs W109
   1,836.175 s (0.8885x, −204.7 s), refine decode/encode 504.295/667.791 s vs
   548.480/826.161 s, Route CPU 189,202.8 vs 254,994.6 s (−25.8%). All
   refine/route/credit/geometry counters are identical to W92/W109.
3. **Wires+Run W110 CPU win did not convert to wall under host load**:
   total CPU 398,794.1 vs 450,800.8 s (−11.5%) and grid_s 163,244.8 vs
   217,417.2 s (−24.9%), `run_position_reads` 32,176,741,158 → 57,488, but
   wall 4,619.210 vs 4,123.393 s (+495.8 s) with `avg_cores` 88.71 vs 113.26
   and `lane_occupancy` 0.760 vs 0.876. This is a shared-host occupancy
   observation, not a counter/artifact change; every grid/order/expansion
   semantic counter matches W92/W109.
4. **Route root encode slightly slower, tail mixed**: root encode 260.804 vs
   243.680 s; fold 192.267 vs 193.805 s; assembly 153.074 vs 115.166 s
   (`chi_count_s` 53.075 vs 36.219, `chi_encode_s` 69.546 vs 50.030);
   hash 55.970 vs 51.176 s; post-tail 424.723 vs 384.319 s.
5. **Timing variation vs W109**: View 155.672 vs 149.976 s; plan
   42.746 vs 52.172 s; finalize 96.870 vs 105.485 s; deterministic counters
   exact.
6. **Deterministic comparison**: 364 selected deterministic fields checked
   against W92 and against W109; `metrics/compare-w92.json` and
   `metrics/compare-w109.json` both have `unexpected_differences: []`. Only
   expected/dynamic differences: W106/W112 vocab source geometry (6 → 32 and
   source page/byte accounting), W112 lift range/wave geometry and
   `array_bound`, host-derived grant/credit/margin, path-length `argv_bytes`
   where applicable, scheduling-dependent `peak_retained_slots`, timing
   `root_census_s`, W110 `run_position_reads`/`grid_cpu_s`, and column path
   strings (bytes/sha256 identical).

## 8. What is NOT claimed / residual blockers

1. **One-day is not met**: 7,761 s = 1.1748x the 6,606 s budget, gap
   **1,155 s (19:15)**. No one-day claim is made; prior projections are not
   claims.
2. **Shared-host timing caveat**: load1 first/peak/last 42.25/303.38/89.22 vs
   W109 11.16/357.14/20.33; avg cores 79.58 vs 94.08. Wires+Run wall +495.8 s
   under lower occupancy masks the measured W112/W111/W110 CPU work. The
   deterministic hashes, counters and output bytes are exact.
3. **W113 did not exercise the W91 mixed direct-m1 path at 100 GB**: all 512
   ranges are oversize (`retained=0`, `deferred=0`), so W84 all-oversize
   `mode=direct` is active (same as W109/W92).
4. **No canonical chunk verify/selfcheck rerun**: W113 did not rebuild/rerun
   the W92 `chi_chunks_selfcheck` or matched-boundary canonical
   verify/convert; exactness is instead proven by rc=0, external pin/size,
   external `cmp_rc=0` against W109 and W92, byte-identical
   plan/ranges/trailer, all 512 chi file SHA-256 equal to W92's recorded
   groups/matched hashes, all five columns byte-identical, and 364
   deterministic fields with no unexpected diff.
5. **Scope**: no token/XSTK2/A10/A10-plan/100 GB token build, no Pile, no
   serving/scale claim beyond this measured ordinary-default byte gate; no
   push/merge; no accepted artifact modified or deleted; no PID kill issued.
6. **Remaining gap is real**: prep and Route now provide measured wins, but
   the ordinary default 100 GB wall remains 1,155 s above one-day. Closing it
   needs measured reductions under realistic shared-host occupancy — the next
   seams remain Wires+Run floors (W110 CPU win not wall-converting at current
   occupancy; cross-stage marker / seam work) and the documented bounded
   Route credit designs, plus any tail/prep residuals — not projections or
   flags.

## 9. Verification, reproduce and artifacts

Run from the receipt root:

```
python3 scripts/collect_evidence_w113.py
bash scripts/verify_w113_outputs.sh
python3 scripts/build_metrics_w113.py
python3 scripts/compare_w113.py
python3 scripts/verify_w113.py --arm /mnt/nvme1n1/erikg/w113/100g-default --receipt . \
  > logs/verification.txt
python3 scripts/build_checks_w113.py
python3 scripts/verify_w113.py --arm /mnt/nvme1n1/erikg/w113/100g-default --receipt .
```

`logs/verification.txt` contains the `W113_DEFAULT_FULL_100G_GATE_PASS` line
with `identity=gitbe7c7b37+dirtyfalse+bundlee30cfff5+bin7bdb2990`,
`pin=312958d1f52a4793`, `size=69146841904`, `rc=0 cmp_rc=0`, geometry/gates,
`w110=run_position_reads57488/Q8`,
`w111=refine_decode_passes2790/tasks3211566`, `w112=lift_ranges32/waves1`,
`wall_full_s=7761`, `prep_s=988.663`, `range_fragment_s=6772.337`,
`wires_run_s=4619.210`, `vs_w92=0.9078x`, `vs_w109=0.9900x`,
`vs_one_day=1.1748x`, `gap_vs_one_day_s=1155`, `one_day_claimed=0`,
`maxrss_kib=463329628`, `pss_peak_kib=463658367`, `load_peak=303.38`.

Receipt artifacts: `README.md`,
`metrics/{metrics,checks,compare-w92,compare-w109}.json`, `identity/` (build
command/log/time/rc, `version.json`, binary/bundle hashes, MANIFEST and bundle
verification, guard, host/bound-inputs before/after), `logs/` (run command,
GNU time, samplers/PSS/waiter/PIDs, stage logs, derived
columns/contexts/chunks/carries/fragments/direct-m1/journal checks/source
markers, `verify/` hashes+`cmp`+chi parity+plan/ranges/trailer comparison),
`scripts/` (evidence collection, output verification, metrics, compare,
checks, final verification, bundle verifier).
