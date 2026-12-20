# W92: fresh ordinary-default full 100 GB exact gate on merged main `263b5896`

Base: `main` `263b589631609c5ad93c41f965088febc6c45b5b` ("docs: record W91 mixed
direct m1 and 10GB"), carrying the W82 baseline (`7fa044c8`/`6a90ef78`:
W70-W76 + W79-W81 + W78) **plus** the merged post-W82 lanes W84/W91 (direct
final m1 emitter-to-container streaming; mixed retained/oversize deferred
mask), W85 (bounded mapped Route payload release window + mapped refine source
decode), W87 (band-local rank-chunk direct View/postings fold prototype,
lab-only), W88 (10 GB gate receipt; no product change), W89 (Wires+Run fastkey
metadata, word_for_span, active range slots 32, 512 KiB child pipes), W90
(prep hash fusion, parallel lift count/route/finish, wave-parallel pack,
raw-fd vocab bucket buffer) and W78/W87 token-space prototype (byte SXI2
unchanged). Isolated worktree only; **no production edits**; receipt commit
only; no push/merge; no Emender/Tier1/Tier2/Architecture-B edits; no accepted
artifact modified or deleted. The build is the **fresh clean ordinary default**
(no `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`) and the run is the
**ordinary default `xsa build` command shape** (no `--pfp`, no internal
`--range-native-*`, no `--expected-sha`/`--expected-size`, no private env).

## 0. Result in one paragraph

The freshly built unconditional default `xsa build` completed the full 100 GB
exact gate with **`rc=0`**, exact canonical output pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, size
**69,146,841,904 B**, and external **`cmp_rc=0`** against the certified
reference container. Plan (`d2c1b61d…`, 50,180 B), ranges (`ranges.txt`,
58,852 B) and trailer (`ad23d48b…`, 2,305,821,176 B) are **byte-identical to
W57 and W82**; all 512 per-range `chi` files are **512/512 SHA-256 identical
to W47, W57 and W82**; all five compact columns are **byte-identical to W69,
W76 and W82**; the range-fragment `identity` object is equal to W82's apart
from the scratch path; 111/111 matched canonical ranges verify/convert
`BYTE_IDENTICAL`; 512/512 contexts have `text_at_calls=0`; journal is v4 /
`complete` / 512 ranges / `chi-only` / tail-v2 with no spool/temp/group
leftovers and only `state/m1-direct.{ckpt,dir}` in `state/`. GNU wall was
**2:22:29 (8,549 s; epoch delta 8,549 s)** vs W82 11,102 s (**0.7700x**,
-2,553 s), W76 12,748 s (**0.6706x**), W69 13,517 s (**0.6325x**), and
**1.2941x the 6,606 s one-day budget** (W82 was 1.6806x). The merged lanes are
visible in the exact counters: **W84/W91 direct final m1 streaming is active
for the all-oversize 100 GB shape** (`RANGE_FRAG_M1_DIRECT mode=direct
ranges=512 runs=31,381,597,694 blocks=30,646,092 direct_blocks=30,645,581
seam_blocks=511 payload_bytes=29,247,940,928 directory_bytes=490,337,472
… peak_reorder_bytes=1,830,173,662 peak_reorder_ranges=22 deferred_ranges=0`),
all 512 fragments have `block_count=0`, `state/m1-direct.ckpt` is 96 B and
`state/m1-direct.dir` 490,337,472 B (16 B/block); fragment bytes fell
**55,738,673,421 → 24,881,763,864 B (-30,856,909,557 B)**, work disk
**101,008,097,026 → 70,641,525,904 B (-30,366,571,122 B)**, and assembly
**722.937 → 361.139 s (0.4995x)** with `ingest_block_s=0.000018` and
`encode_sum_s=0`. **W85** Route build was **2,018.840 → 1,730.174 s
(0.8570x)** with Route build max RSS **335,897,404 → 228,048,972 KiB (320.3 → 217.5 GiB; 0.6789x)** and
overall PSS file peak **328,750,237 → 222,808,196 KiB (-105,942,041 KiB; bounded 2 GiB release window)**, at the honest cost of Route CPU 194,079.6 → 229,329.5 s (+18.2%; root encode
wall 437.473 → 258.076 s while CPU rose 9,187.5 → 25,955.6 s under release
refaults). **W89** Wires+Run session was **5,821.050 → 4,271.662 s
(0.7338x; -1,549.388 s)**, stream wall **5,685.199 → 4,121.631 s (0.7250x)**,
`active_range_cap=32`, `lane_occupancy=0.983781`, `grid_s` 224,010.2 →
161,580.1 s (0.7213x), `pipe_block_s` 945,313.8 → 360,119.3 s, tiles
9,988,534 unchanged. **W90** prep was **1,952.862 → 1,632.807 s (0.8361x;
-320.055 s)** with lift 526.005 → 384.674 s (`count` 57.268 → 10.145,
`route` 188.331 → 102.525, `finish` 29.509 → 15.424), parse columns 483.576 →
400.173 s, post-vocab finalize 189.019 → 93.255 s, and vocab 629.758 →
662.121 s (+5.1%; see §7). **W92 default full gate PASS**; the one-day wall is
still blocked at 1.2941x (1,943 s over budget).

## 1. Fresh clean default build and identity

Clean worktree at `263b589631609c5ad93c41f965088febc6c45b5b` (`git status
--porcelain` empty before build; receipt files were added only after identity
capture), isolated target `/tmp/w92-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w92-target-default \
  /usr/bin/time -v -o identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **4:48.47**
(user 518.11 s, sys 47.96 s, max RSS 3,724,276 KiB,
`identity/build-default.time.txt`, exit 0). Bundle:
`/tmp/w92-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-mxb9b2lx/bundle`
(`identity/bundle-path.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=263b589631609c5ad93c41f965088febc6c45b5b dirty=false source_sha256=ff01201ef507305d152c53bd00c5cf95b7d87f7f0aeaed0e6baa1ddf7360d8b8 bundle=439e50d86a5da74b25db8066fedb80d5ba85e5c2a4d8a5f7c44de639f4a3761f` |
| binary SHA-256 | `c5c64866bc57224573b0b0353e127f25799f562fce277c462280bef6f9cae912` |
| bundle SHA-256 (of MANIFEST) | `439e50d86a5da74b25db8066fedb80d5ba85e5c2a4d8a5f7c44de639f4a3761f` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| chi tools | `chi_witness_chunks_test` `70fcb13e…`; `chi_chunks_selfcheck` `74b75ed9…` (byte-identical to W82/W76) |
| chi selftest | `CHI_CHUNKS_SELFTEST_PASS roundtrips=770 determinism=136 queries=2400 refusals=24 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025 cursor_merges=7060 append_merges=6 append_determinism=4 fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4 synthetic512_windows=64` |
| W87/W78 presence | W87 is lab-only (`lean/BandLocalFold.lean`, receipt `band-local-core-w87/`), no default product path change; `xsa token-build` / `xsa token-view` exist and `tokenizers 0.22.2` compiles into the binary; product SXI2 bytes unchanged (`cmp_rc=0`) |

Every build and run used an `env -i` environment with no `XSA_BUILD_*`, no
`PFP_*` and no `ONE_EXPANSION_*` env. `source_sha256=ff01201e…` is the merged
W82+W84/W85/W87-W91+W78 tree at `263b5896`.

## 2. Ordinary default full 100 GB command and monitoring

Exact wrapper (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w92/100g-default`:

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w92-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w92/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w92/100g-default/out/index
```

- No `--pfp`, no `--range-native-*`, no `--expected-sha`/`--expected-size`, no
  private env (asserted by `scripts/verify_w92.py` against `logs/command.sh`).
- Detached under `setsid nohup` with a 60 s process/load/free sampler
  (including prep child `pfp_parse`/`pfp_lift`/`pfp_vocab` comm/RSS), a 30 s
  `smaps_rollup` PSS sampler for `range_fragment`, and a waiter. 138 arm
  samples and 105 PSS samples were captured (`logs/samples.tsv`,
  `logs/pss-samples.tsv`). PID table: wrapper 3777840, `/usr/bin/time`
  3777845, `xsa` 3777846, helper `range_fragment` 3808295, samplers/waiter
  3777909/3777910/3777911 (`logs/pids-captured.txt`).
- Inputs: raw `/mnt/nvme2n1/erikg/pile-head100.txt` 100,000,000,000 B; map
  `/mnt/nvme2n1/erikg/pilemap100`; read-only canonical reference
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  (69,146,841,904 B, SHA-256 `312958d1…`; not modified).
- Start `2026-12-20T13:49:23Z` (epoch 1797774563) -> end
  `2026-12-20T16:11:52Z` (epoch 1797783112); waiter done
  `2026-12-20T16:11:58Z`.

## 3. Exact result

- `rc=0`, GNU time `Exit status: 0`; `logs/arm-time.txt`: wall **2:22:29
  (GNU 8,549 s; epoch delta 8,549 s)**, user 811,486.04 s + sys 42,607.49 s
  = **854,093.53 CPU-s (99.91 avg cores; GNU 9989%)**, max RSS
  **470,004,080 KiB (~448.2 GiB)**, sampled PSS peak **470,303,067 KiB**
  (anon 267,322,404; file 222,808,196), major/minor faults 79,985,132 /
  1,401,026,648; FS inputs/outputs 953,625,080 / 3,644,097,704.
- External `sha256sum`: `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (`logs/verify/index.sha256`, 52.68 s); exact size 69,146,841,904 B
  (`logs/verify/index-size.txt`).
- **External `cmp_rc=0`** against the certified reference
  (`logs/verify/cmp-rc.txt`, empty `cmp.txt`, 19.10 s, `cmp-time.txt`); the
  reference SHA-256 is the same pin (`logs/verify/reference.sha256`).
- Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
  (50,180 B), ranges (`ranges.txt`, 58,852 B) and trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) are **byte-identical to W57 and W82**.
- Per-range chi parity: all **512/512** per-range `chi` files are SHA-256
  identical to W47, W57 and W82 (`logs/verify/matched-w47-byte-identical.txt`),
  and external `sha256sum` over all 512 files equals every `groups.ndjson`
  record (`files=512 unique=512 mismatches=0 bad=[]`).
- Columns: parse.u64 `0c8ee022…` (12,725,338,016 B), typemeta `6858f628…`
  (18,563,165,389 B), inverse `30ae91c2…` (12,725,338,016 B), histogram
  `d8bd9ad3…` (2,048 B), vocab `64bfd881…` (117,967,420,633 B) are
  **byte-identical to W69, W76 and W82**. The range-fragment `identity`
  object equals W82's on every path/sha/bytes/geometry field except the
  scratch-root path (W90 hash-fusion preservation).
- Output + retained work: **139,788,367,808 B** (W82 170,154,938,930 B;
  -30,366,571,122 B); full scratch **301,769,645,294 B** (W82
  332,136,216,421 B; -30,366,571,127 B).

## 4. Default geometry, policy and contract evidence

Raw lines are in `logs/stages.stderr`, `logs/errors.log`,
`logs/assemble.stderr`, `logs/fold.stderr`, `logs/features-w84-w91.txt`,
`logs/source-markers-w84-w91.txt`, `logs/journal.json`,
`logs/groups.ndjson`, `logs/contexts.txt`, `logs/chunks.txt`,
`logs/journal-checks.txt`, `logs/columns.txt`, `logs/fragment-v3.txt`,
`logs/direct-m1.txt`, `logs/carries.txt`, `logs/disk-usage.txt`.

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
  publishes=1`; exactly one `RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=1730.173522
  cpu_s=229329.452648 maxrss_kib=228048972` and
  `RANGE_FRAG_ROUTE_PHASES view_s=192.898865 route_s=1534.177356
  root_census_s=5.383206 root_plan_s=0.397310 root_encode_s=258.075796
  refine_s=1259.305789 refine_decode_s=502.676200 refine_encode_s=742.442596
  refine_space_s=4.304581 planner_s=0.486501 prepare_s=0.486547
  engine_s=1727.562768 route_wall_s=1730.173522 route_cpu_s=229329.452648
  refine_parents=2315 refine_steps=11566 refine_splits=2315 refine_unary=0
  refine_keep=0 refine_write_offsets=173378553358 root_buckets=36590
  final_bands=10171 max_depth=555 refined_offsets=173378553358
  root_offsets=84966237833 posting_extent=162447153728
  posting_peak=162447153728 posting_ram=0 workers=256 grant=1073741824
  maxrss_kib=228048972 pss_file_kib=219111717`; plan `RANGE_FRAG_PLAN
  n=100000000001 m=3181334488 jobs=10171 ranges=512 requested=512
  target=100000000` and `RANGE_FRAG_PLAN_PHASES plan_s=38.885843
  ... parallel_workers=256`.
- **W79/W85 mapped Route encode + adaptive rung + bounded release window**:
  `PFP_ROUTE_OCCUPANCY team=256 root_encode_lanes=256
  root_encode_enc_type=128 root_encode_cpu_s=25955.621116
  root_encode_wall_s=258.075796 root_encode_avg_cores=100.57 ...
  refine_decode_cpu_s=109769.470877 refine_decode_wall_s=502.676200
  refine_decode_avg_cores=218.37 refine_encode_cpu_s=70061.201484
  refine_encode_wall_s=742.442596 refine_encode_avg_cores=94.37
  refine_witness_s=3.809244 refine_encode_batches=471
  refine_encode_threads_min=256 refine_waves_min=1 refine_waves_singletons=204
  refine_encode_direct=0 refine_decode_chunk_passes=2790
  refine_decode_chunk_tasks=3211566 refine_encode_stage_batches=471
  refine_encode_stage_out_peak=0 root_encode_map=1
  refine_encode_map_batches=471 refine_encode_map_out_peak=4992909080`.
  All EF payload writes remain mapped (`root_encode_map=1`,
  `refine_encode_stage_out_peak=0`); the W85 2 GiB per-team release window
  bounds Route build max RSS at **228,048,972 KiB (~217.5 GiB)** vs W82
  335,897,404 KiB (~320.3 GiB), ratio **0.6789x** (-107,848,432 KiB); Route
  PSS file 219,111,717 KiB and overall PSS file peak 222,808,196 KiB vs W82
  328,750,237 KiB. `root_encode_wall_s` fell 437.473 → 258.076 s while CPU
  rose 9,187.5 → 25,955.6 s (avg cores 21.00 → 100.57), and
  `refine_encode_wall_s` fell 917.273 → 742.443 s; `refine_decode_wall_s` was
  444.886 → 502.676 s (+13.0%; CPU +12.3%). Route total CPU rose 194,079.6 →
  229,329.5 s (+18.2%) while wall fell 2,018.840 → 1,730.174 s (0.8570x,
  -288.666 s) because average cores rose 96.13 → 132.55.
- **W60 compact columns / dictionary census**: `logs/columns.txt`:
  `parse.u64` 12,725,338,016 B (`XSCIDS01 m=3181334488 k=2062573925
  width=4`); `typemeta` 18,563,165,389 B (`XSCTYP01 k=2062573925
  m=3181334488 n=100000000000 terminal_id=862800296 freq_width=4
  stride_width=5`); `inverse` 12,725,338,016 B (`XSCINV01
  m=3181334488 width=4`); `vocab` 117,967,420,633 B; `histogram` 2,048 B.
  Columns total **161,981,264,102 B** (all five byte-identical W69/W76/W82).
  `PFP_VIEW_SCRATCH scratch_bytes=74363693677 stride_bytes=0
  input_parse_bytes=12725338016 input_vocab_bytes=117967420633`;
  `PFP_RADIX w=555 buckets=247681 ranges=10171 dictionary=2062573925
  census_bytes=625597046982 census_s=508.059406 refined_offsets=173378553358
  ... source=dictionary_typemeta root_offsets=84966237833
  root_census_s=5.383206 census_unit=logical_key_bytes max_depth_used=555
  multiword_buckets=0 target=16579293`.
- **W80 parallel View census + parse root-scatter cap**:
  `PFP_VIEW_PHASES ... census_s=0.674867 scatter_s=60.572343 plcp_s=116.290055
  rmq_s=1.840538 total_s=179.378707` (census 0.0194x W76 34.742897; total
  1.203x W82 149.162 due contended scatter/plcp);
  `PFP_PARSE ... scan_s=67.958123 root_s=42.927601 radix_s=48.954885
  gather_s=79.441704 name_s=67.556712 workers=32 root_workers=8` (root_s
  42.928 vs W82 44.376; phase sum 306.839 vs W82 368.738); both
  `PFP_ID_PARSE` lines report `root_workers=8`.
- **W62 single-order pipeline / one expansion**: `RANGE_FRAG_JOB_PIPELINE
  jobs=10171 ranges=512 order_calls=10171 order_desc=84966237833
  expand_rows=100000000000 rows=100000000000 tiles=9988534
  order_s=249645.642435 grid_s=161580.097525 tile_plan_s=5380.809235
  expand_s=621417.304012 sink_s=107388.401470 scan_wall_sum=51066.842842
  emit_wall_sum=117017.209397 pool_cap=5658841344
  peak_retained_slots=5657527965 boundary_probes=511
  boundary_desc=5050134714 phase_jobs=10171 phase_m11=490337464
  pipe_block_s=360119.331965 cat_wait_s=2442.910302
  drain_wait_s=52932.477437 merge_s=17.905928`; `RANGE_FRAG_OVERLAP_PHASES
  schedule=lpt stream_wall_s=4121.631409 ... lane_occupancy=0.983781
  proc_cpu_s=541249.271236 child_cpu_s=47442.554864 total_cpu_s=588691.826100
  avg_cores=142.829809 ... overlap_s=3907.052789
  emit_before_all_scans=503 pending_peak=47 ready_queue_peak=15 credit_hits=0
  scan_inflight_peak=256 ready_credit=256 scan_window=256 job_pipeline=1
  order_workers=256 expand_threads=256 active_range_cap=32
  pool_cap=5658841344 peak_retained_slots=5657527965`;
  `RANGE_FRAG_WIRES ranges=512 runs=31381597694 fresh=426 open=85
  wires_s=4232.549704 lane_prepare_s=0.059307 order_calls=10171
  order_desc=84966237833 expand_rows=0 order_s=249645.642435
  expand_s=0.000000`; `RANGE_FRAG_RUN ranges=512 lanes=256
  rows=100000000000 order_calls=0 order_desc=0 expand_rows=100000000000
  order_s=0.000000 expand_s=621417.304012 wall_s=4121.631409`;
  `RANGE_FRAG_SESSION_PHASES plan_s=38.887592 wires_s=4271.661995
  run_s=0.000044 session_wall_s=6051.066415`. `RANGE_FRAG_OVERLAP
  ranges=512 lanes=256 scans=512 emits=512 rows=100000000000 order_calls=0
  order_desc=0 order_s=0.000000 expand_rows=100000000000
  order_pass_calls=10171 order_pass_desc=84966237833
  order_pass_s=249645.642435 job_pipeline=1`; `RANGE_FRAG_RETAIN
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
  bytes=6362668980 cpu_s=3103.754153`; `PFP_WIRES_RUN_CERT parallel=1
  threads=256 wall_s=38.407373 ops=2589075429 after_head=2062573925
  bytes=6362668980`; `PFP_WIRES_RUN_POLICY schedule=lpt lanes=256
  ranges=512 ready_credit=256 scan_window=256 cert_threads=256 stream=1
  bounded_queue=1 default_activation=ACTIVE`.
- **W89 Wires+Run compute/occupancy**: `active_range_cap` 16 → **32**,
  `expand_threads=256`, 512 KiB row-consumer pipes, fastkey `Slot.code`
  metadata + `slot_cmp_known`/`slot_seam_known` + `View::word_for_span`
  (markers in `logs/source-markers-w84-w91.txt`). Wires+Run session
  **5,821.050 → 4,271.662 s (0.7338x; -1,549.388 s)**, stream wall
  **5,685.199 → 4,121.631 s (0.7250x; -1,563.568 s)**; `grid_s` 224,010.2 →
  161,580.1 s (0.7213x); `order_s` 250,784.5 → 249,645.6 s (0.9955x);
  `pipe_block_s` 945,313.8 → 360,119.3 s; `expand_s` 1,223,711.3 →
  621,417.3 s (of which non-pipe expand 278,397.6 → 261,298.0 s = 0.9386x);
  `sink_s` 75,993.6 → 107,388.4 s (1.413x); `drain_wait_s` 26,170.2 →
  52,932.5 s; `cat_wait_s` 18.5 → 2,442.9 s; `merge_s` 9.181 → 17.906 s;
  total CPU 658,096.3 → 588,691.8 s (0.8945x); avg cores 115.76 → 142.83;
  `lane_occupancy` 1.000 → 0.983781; tiles 9,988,534 (unchanged W81 grain,
  0.1927x W76).
- **W70 fragment v3 / W84/W91 direct final m1 streaming**:
  `logs/fragment-v3.txt` and independent 512-header read: all **512/512**
  fragments `XSBFRG01` version **3**, **`block_count=0` (sum 0)**,
  `fragment_bytes=24,881,763,864`, `m11_count=490,337,464`,
  `m12_count=30,646,092`, `m13_count=862,898,581`,
  `m13_stage_dir_bytes=3,145,728`. Direct path:
  `RANGE_FRAG_M1_DIRECT mode=direct ranges=512 runs=31381597694
  blocks=30646092 direct_blocks=30645581 seam_blocks=511
  payload_bytes=29247940928 directory_bytes=490337472 reorder_window=64
  reorder_credit=4294967296 peak_reorder_bytes=1830173662
  peak_reorder_ranges=22 deferred_ranges=0 m1_crc=3141219059
  directory_fnv=13180333119927279906`; `state/m1-direct.ckpt` **96 B**
  (`XSAM1DR1`, version 1, range_count 512, runs_total 31,381,597,694,
  block_count 30,646,092, payload 29,247,940,928, directory 490,337,472,
  direct 30,645,581, seam 511, checksum ok) + `state/m1-direct.dir`
  **490,337,472 B** (16 B/block); no `RANGE_FRAG_M1_DEFER`/`M1_HOLD`/
  `M1_REBUILD` at 100 GB because all 512 ranges are oversize (`retained=0`,
  `deferred=0`) so the W84 all-oversize direct path is active (the W91 mixed
  deferred-mask path is not triggered here; it is present in the merged source
  and was validated at 10 GB in `direct-m1-mixed-w91/`). Assembly adoption
  `RANGE_FRAG_M1_ADOPT mode=direct ... ranges=512 runs=31381597694
  blocks=30646092 direct_blocks=30645581 seam_blocks=511
  payload_bytes=29247940928 directory_bytes=490337472`; `BOUNDARY_CONCAT_PROFILE
  blocks=30646092 lanes=256 queue=0 m1_direct_blocks=30645581
  m1_seam_blocks=511`; `BOUNDARY_ASSEMBLE_PROFILE payload_bytes=29247940928
  directory_bytes=490337472 blocks=30646092 m11=490337464 m12=30646092
  m13=862898581 chi_raw=24185339204 chi_distinct=24185339204
  chi_overlaps=0 chi_runs=512`; fragment bytes removed vs W82
  **30,856,909,557 B**, work disk removed **30,366,571,122 B** (state adds
  490,337,568 B = 96 + 490,337,472), scratch removed **30,366,571,127 B**.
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
  argv_tail_paths=0 argv_bytes=329 credit_bytes=662933136384`; `BALANCED_FOLD
  shards=512 merges=511 rows=100000000001 acc_bytes=4252773328
  acc_sha256=534ad2831d929e519cdfbb8acbc49b52528c1f2f3ababc2269bfe7eeed1d5473
  workers_cap=16 workers_used=16 acc_heap_bytes=18916134208
  credit_bytes=662933136384 resident_peak_bytes=19318964328 spill_files=0
  spill_files_deleted=0 spill_bytes=0 spill_bytes_read=0 spill_peak_bytes=0`;
  `RANGE_FOLD tails=512 ... bytes=2305821176 contract=xsa-range-tail-v2
  credit_bytes=662933136384 workers_used=16 spill_files=0 ...`. Credit differs
  from W82 660,152,337,408 because the box MemAvailable-derived grant was
  larger at fold start (same mechanism as vocab grant); no `fold.spill.*`;
  `state/` holds only direct m1 files; range scratch empty; trailer
  byte-identical to W57/W82.
- **W74 bounded chi-union**: `XSA_CHI_CHUNK_MERGE fragments=512 chunks=369287
  ranges=64 windows=32768 max_active=512 max_block_bytes=7680
  cursor_buffer_credit_bytes=503316480 budget_bytes=1006632960
  reader_files=512 reader_fds=64 fd_cache_max=64 fd_cache_opens=4179228
  fd_cache_evictions=4179164 fd_cache_hits=1786794 fanin_limit=64
  max_tree_fanin=64 max_tree_depth=2`; `XSA_CHI_UNION_EXTERNAL
  reason=auto_raw_exceeds_grant chunk_source=grant fragments=512 runs=512
  ranges=64 raw=24185339204 distinct=24185339204 duplicates=0
  chunk_values=7864320 generation_workers=1 generation_s=90.868128
  count_s=35.365087 encode_s=47.327818 peak_rss_kb=550060`;
  `XSA_CHI_UNION_SORTED ... min_range=372504954 max_range=381246208
  external=1`; `BOUNDARY_FULL_M5 fragments=512 raw=24185339204
  chi=24185339204 overlaps=0 bytes=12194502226 union=external_sorted`.
- **W75/W90 vocab and root census**: `PFP_VOCAB_BUCKETS k=2062573925
  bytes=117967420633 source_ranges=6 target_ranges=1 source_pages=23775527
  source_bytes=97384556544 fragments=2062573925 request_spool=49501774200
  payload_spool=0 block=1048576 workers=32 groups=6`; `XSA_SHAPE site=vocab
  choice=buckets footprint=136530586022 grant=660200862720
  reason=forced_buckets margin=41262553920 sequential_footprint=183969786225
  request_bytes=49501774200 tagged_payload_min=134468012025`; `PFP_VOCAB
  k=2062573925 bytes=117967420633 sha=64bfd881…` (exact W69/W76/W82 vocab).
  Group count **6** vs W82 **7** is explained by the box grant: W82 vocab
  grant 612,006,936,576 B vs W92 660,200,862,720 B (MemAvailable-derived at
  stage start); vocab bytes/hash and `payload_spool=0` are identical.
  Root census 5.383206 s vs W82 9.545808 s (both far below W69 39.024 s).
- **Contexts / journal / leftovers**: 512/512
  `full/range.<g>/context.stderr` contain one `SIDEBAND_TIME` and
  `text_at_calls=0`; `journal.format=xsa-range-fragment-v4`,
  `state=complete`, `ranges=512`, `writer_mode=chi-only`,
  `tail_contract=xsa-range-tail-v2`, `groups.count=512`; `groups.ndjson` 512
  records g=0..511 all `writer_mode=chi-only`, no `group` key, no `chi_carry`,
  basis plan SHA `d2c1b61d…`; zero files matching `rows.*`, `sideband.*`,
  `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`, `*.tmp`, `*.temp`,
  `*.tmp-range-fragment`, `.route-dir-*`, `fold.spill.*`; `state/` has only
  `m1-direct.ckpt` and `m1-direct.dir`; all range scratch dirs empty; no
  `group` artifact; no scratch-root tmp. Compressed chunks: 369,287 chunks /
  38,403,890,676 B (raw 193,482,713,632 B, saved 155,078,822,956 B / 80.15%);
  512/512 `ONE_EXPANSION_WRITER` (`state_ok=1 carry_ok=1`) and 512/512
  `ONE_EXPANSION_CHUNK_MERGE`; writer totals `events=31381597694
  ordinary=24185279296 deferred=59905 finish=3 total=24185339204`.
- **Chunk selfcheck / canonical parity**: `logs/verify/chunk-selfcheck.txt`
  `CHUNK_SELFCHECK_PASS ranges=512 raw=24185339204 unique=24185339204
  chunks=369287 bytes=38403890676` (rc 0; 12:19.29 wall). External chi file SHA
  check `files=512 unique=512 mismatches=0 bad=[]`; 512/512 SHA identical to
  W47, W57 and W82. The plan equals W47/W57/W82, so 111/512 range boundaries
  match W37/M5; canonical `chi_witness_chunks_test verify` on all **111/111:
  `exact=1`**, and `convert` outputs **111/111 `BYTE_IDENTICAL`** to our chunk
  files (`logs/verify/chunk-verify-matched.txt`,
  `chunk-convert-matched.txt`, rc 0); global exactness is proven by
  `cmp_rc=0` and identical plan/ranges/trailer/columns.

## 5. Phase timings and comparison vs W82 / W76 / W69 / one-day

All timings are from `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, GNU time and file mtimes (`logs/columns-timing.json`,
`metrics/metrics.json`).

### 5.1 W92 full default pipeline

| phase | W92 default | note |
|---|---:|---|
| GNU wall (13:49:23Z -> 16:11:52Z) | **8,549 s** (`2:22:29`) | epoch delta 8,549 |
| CPU user + sys / avg cores | 854,093.53 s / **99.91** | GNU 9989% |
| **pre-helper parse/vocab/columns setup** | **1,632.807 s** | 27:13 |
| — parse columns (raw -> parse.u64/typemeta) | 400.173 s | W82 483.576 s (0.8275x); `root_workers=8` |
| — id-parse / lift / compact inverse | 477.258 s | W82 650.510 s (0.7337x); `PFP_LIFT_TIME total 384.674` |
| — vocab (`PFP_VOCAB_BUCKETS`, groups=6) | 662.121 s | W82 629.758 s (1.0514x); `payload_spool=0`; grant 660.2 GB vs W82 612.0 GB |
| — post-vocab column finalize / handoff | 93.255 s | W82 189.019 s (0.4934x); hash/receipt fusion |
| **range-fragment portion (helper start -> end)** | **6,916.193 s** | 1:55:16; 0.7559x W82 |
| — helper run-native (`RANGE_NATIVE_SELF`) | 6,101.566 s | W82 7,969.866 s (0.7656x) |
| — View (`PFP_VIEW_PHASES`) | 179.379 s | census 0.675 / scatter 60.572 / plcp 116.290 / rmq 1.841; scratch 74,363,693,677 B |
| — Route build (`builds=1`) | **1,730.174 s** | view 192.899 / route 1,534.177 / root_x 258.076 / refine 1,259.306; maxrss 228,048,972 KiB |
| — plan phase (`RANGE_FRAG_PLAN_PHASES`) | 38.886 s | jobs 10,171 / ranges 512 |
| — Wires+Run (W62 session wires phase) | **4,271.662 s** | stream wall 4,121.631; Wires line 4,232.550; Run line 4,121.631 |
| — session wall (`RANGE_FRAG_SESSION_PHASES`) | 6,051.066 s | route 1,730.174 + plan 38.888 + wires 4,271.662 + overhead |
| **post-helper tail** | **814.627 s** | 13:35 |
| — helper exit wait | 10.678 s | |
| — fold (`RANGE_FOLD tails=512`) | 286.412 s | trailer 2,305,821,176 B; list transport, 0 spills |
| — gap to assembly | 6.070 s | |
| — assemble (`RANGE_FRAG_ASSEMBLE_PHASES`) | **361.139 s** | direct m1 adoption; `ingest_block_s=0.000018`, `encode_sum_s=0`; `SXI2_PASS`; W74 fan-in |
| — hash (assemble -> journal.json) | 52.752 s | |
| — group journal/checkpoint | 47.715 s | |
| — finish/cleanup | 49.862 s | |

### 5.2 Comparison (honest, shared-host observation)

| quantity | W92 default full 100 GB | W82 default full 100 GB | W76 default full 100 GB | W69 default full 100 GB | W92/W82 / note |
|---|---:|---:|---:|---:|---|
| full pipeline wall | **8,549 s** | 11,102 s | 12,748 s | 13,517 s | **0.7700x (-2,553 s)**; vs 6,606 s budget **1.2941x** (W82 1.6806x) |
| CPU total / avg cores | 854,093.53 s / 99.91 | 895,102.86 s / 80.63 | 961,112.21 s / 75.39 | 873,282.87 s / 64.61 | 0.9542x CPU; higher occupancy |
| GNU max RSS / PSS peak | 470,004,080 / 470,303,067 KiB | 461,605,840 / 461,699,246 | 461,723,196 / 461,875,462 | 450,737,616 / 451,061,480 | 1.0182x / 1.0186x; helper peak dominated |
| PSS anon / file peak | 267,322,404 / 222,808,196 KiB | 263,098,424 / 328,750,237 | 261,405,696 / 218,886,244 | 259,134,640 / 219,111,112 | anon +1.6%; file **-32.2%** (W85 release window) |
| pre-helper setup | **1,632.807 s** | 1,952.862 s | 2,070.360 s | 3,704.474 s | **0.8361x (-320.1 s)**; 0.2472x budget |
| — parse columns | 400.173 s | 483.576 s | 552.797 s | 556.074 s | 0.8275x |
| — id-parse / lift / inverse | 477.258 s | 650.510 s | 683.354 s | 1,492.152 s | 0.7337x; lift 384.674 (0.7313x W82) |
| — vocab | 662.121 s | 629.758 s | 630.921 s | 1,462.070 s | **1.0514x**; grant/group change, bytes exact |
| — post-vocab finalize | 93.255 s | 189.019 s | 203.288 s | 194.178 s | 0.4934x; hash/receipt fusion |
| range-fragment portion | **6,916.193 s** | 9,149.138 s | 10,677.640 s | 9,812.526 s | **0.7559x (-2,232.9 s)**; 1.0470x budget |
| helper run-native | 6,101.566 s | 7,969.866 s | 9,405.828 s | 7,958.227 s | 0.7656x |
| View | 179.379 s | 149.162 s | 209.445 s | 198.950 s | 1.2026x (census 0.675 s; scatter/plcp contended) |
| Route build | **1,730.174 s** | 2,018.840 s | 2,525.081 s | 2,124.385 s | **0.8570x (-288.7 s)**; 0.8144x W69; max RSS 228,048,972 KiB (~217.5 GiB; 0.6789x) |
| plan phase | 38.886 s | 57.992 s | 48.566 s | 44.804 s | 0.6705x |
| Wires + Run (session wires) | **4,271.662 s** | 5,821.050 s | 6,766.693 s | 5,752.096 s | **0.7338x (-1,549.4 s)**; 0.6466x budget |
| — overlap stream wall | 4,121.631 s | 5,685.199 s | 6,612.841 s | 5,634.587 s | 0.7250x |
| fold | 286.412 s | 289.574 s | 295.198 s | 275.344 s | 0.9891x |
| assembly | **361.139 s** | 722.937 s | 811.659 s | 1,394.414 s | **0.4995x (-361.8 s)**; direct m1, 0.2857x W69 |
| post-helper tail | 814.627 s | 1,179.272 s | 1,271.812 s | 1,854.299 s | 0.6908x |
| work disk (`range-fragment`) | **70,641,525,904 B** | 101,008,097,026 B | 101,008,097,212 B | 110,145,026,412 B | **0.6994x (-30.37 GB)** |
| output | 69,146,841,904 B | same | same | same | exact pin |
| fragments / columns | 24,881,763,864 / 161,981,264,102 B | fragments 55,738,673,421; columns same | fragments 55,738,673,421 | columns same | fragments **-30.86 GB**; columns byte-identical |
| load1 sampled first/peak/last | 5.86 / **281.29** / 17.28 | 5.71 / **273.42** / 7.73 | 6.41 / 507.86 / 22.82 | 5.85 / 233.67 / 9.46 | peak similar to W82, high vs W76 |

**Contention caveat (honest):** W92 ran with sampled load1 first/peak/last
**5.86 / 281.29 / 17.28** (W82 5.71 / 273.42 / 7.73; W76 6.41 / 507.86 /
22.82). The peak is largely self-induced (256-thread helper); shared-host
activity was present before/after (`logs/processes-before-arm.txt`,
`logs/processes-after-arm.txt`). Wall/CPU/phase deltas are shared-host
observations, **not** a controlled speedup measurement; deterministic
counters, hashes and output bytes are exact and independently checked. W82
and W92 had comparable peak load, and W92 CPU total fell 4.6% while avg cores
rose 80.6 → 99.9; W85 Route wall fell 14.3% while its CPU rose 18.2% (so the
Route wall gain is not merely lower contention, and the RSS bound is a
deterministic counter). The W89 Wires+Run wall/CPU deltas combine W89 code
with the same high-load regime and are directional.

## 6. Disk and host

- Work disk at end (`work/range-fragment`): **70,641,525,904 B**:
  `full` 42,658,289,205 B (`chi` 38,403,890,676 B + tails + writer logs),
  `fragments` 24,881,763,864 B (v3, `block_count=0`), `wires`
  299,545,120 B, `carries` 4,268,032 B (512 x 8,336 B compact only),
  `trailer` 2,305,821,176 B, `logs` 600,618 B, `state` 490,337,568 B
  (`m1-direct.ckpt` 96 B + `m1-direct.dir` 490,337,472 B). Versus W82:
  `fragments` -30,856,909,557 B, `state` +490,337,568 B,
  `full` +493 B, `logs` +516 B, work total **-30,366,571,122 B**.
- Output `out/index` **69,146,841,904 B** (hardlink to scratch/index);
  retained work + output **139,788,367,808 B** (W82 170,154,938,930 B).
  Full scratch including ordinary column setup **301,769,645,294 B**
  (columns 161,981,264,102 B + work 70,641,525,904 B + hardlinked index
  69,146,841,904 B + directory accounting; W82 332,136,216,421 B).
- Host before arm: Mem available **838,620 MB** of 1,031,835 MB; free
  `/mnt/nvme1n1` 5,796,347,764,736 B, free `/mnt/nvme2n1`
  5,195,901,067,264 B, load `6.02 13.97 52.09`. During arm: free
  `/mnt/nvme1n1` min sampled **5,288,732,745,728 B** -> after
  5,494,565,228,544 B; free `/mnt/nvme2n1` min **5,195,880,435,712 B** ->
  after 5,195,883,864,064 B. After-arm load `8.48 18.13 62.91`; Mem
  available 835,562 MB; swap used 8,191 MB (full before and after, not
  touched by W92).

## 7. Differences vs W82, findings and regressions (reported, not hidden)

- **W84/W91 direct final m1 streaming (new at 100 GB)**: all 512 ranges are
  oversize (`load 133,531,720..186,400,877 > slot_cap 22,104,849`), retained
  0, so the W84 all-oversize direct path is active (`mode=direct`,
  `deferred_ranges=0`); the W91 mixed retained/oversize deferred-mask path is
  not triggered at 100 GB but its code is present (markers in
  `source-markers-w84-w91.txt`) and was validated at 10 GB in W91. Results:
  all 512 fragments `block_count=0`; direct 30,645,581 + seam 511 = 30,646,092
  blocks; payload 29,247,940,928 B; dir 490,337,472 B; peak reorder
  1,830,173,662 B (≤4 GiB), peak reorder ranges 22; fragments -30.86 GB;
  work -30.37 GB; assembly 722.937 → 361.139 s (0.4995x), with
  `ingest_block_s` 297.600 → 0.000018 s and `encode_sum_s` 418.054 → 0;
  exact output/plan/ranges/trailer/columns unchanged (`cmp_rc=0`). Honest
  cost: `state/` now retains 490.34 MB (checkpoint + directory stage) until
  assembly, and assembly `wait_sum_s` fell 119,444 → 164 s while `m13` ingest
  stayed 151.0 → 156.5 s.
- **W85 bounded mapped Route release window + mapped refine decode**: Route
  build max RSS 335,897,404 → **228,048,972 KiB (0.6789x, -102.9 GiB)**,
  overall PSS file peak 328,750,237 → **222,808,196 KiB (-105,942,041 KiB)**.
  Route wall 2,018.840 → 1,730.174 s (0.8570x). Root encode wall 437.473 →
  258.076 s while CPU 9,187.5 → 25,955.6 s (2.825x; avg cores 21.00 → 100.57)
  — the 2 GiB release window trades refault/CPU for bounded resident PTEs;
  refine encode wall 917.273 → 742.443 s with CPU 61,969.8 → 70,061.2 s
  (+13.1%); refine decode wall 444.886 → 502.676 s (1.130x) with CPU +12.3%;
  `refine_encode_stage_out_peak=0`, `refine_encode_map_batches=471`,
  `refine_encode_map_out_peak=4,992,909,080` (W82 1,532,607,312). Route total
  CPU rose 18.2% (194,079.6 → 229,329.5 s) but wall fell because avg cores
  rose 96.13 → 132.55. The RSS bound is below the ~1 TB host and keeps the
  overall process peak at 470.0 GB (helper-dominated, W82 461.6 GB).
- **W89 Wires+Run compute/occupancy**: Wires+Run session 5,821.050 →
  4,271.662 s (0.7338x; -1,549.4 s); stream wall 5,685.199 → 4,121.631 s
  (0.7250x); total CPU 658,096 → 588,692 s (0.8945x); avg cores 115.76 →
  142.83. `active_range_cap=32` (W82 16), `expand_threads=256`; `grid_s`
  224,010 → 161,580 s (0.7213x); `order_s` 250,785 → 249,646 s (flat);
  `pipe_block_s` 945,314 → 360,119 s; non-pipe expand 278,398 → 261,298 s
  (0.9386x); `sink_s` 75,994 → 107,388 s (1.413x), `drain_wait_s` 26,170 →
  52,932 s, `cat_wait_s` 18.5 → 2,442.9 s, `merge_s` 9.18 → 17.91 s.
  Tiles remain 9,988,534 (0.1927x W76). `lane_occupancy` 1.000 → 0.983781.
  Fastkey/word_for_span/pipe/active-slot source markers are recorded; exact
  order/expansion/grid counters unchanged (`order_calls=10171`, Run order 0,
  one expansion, rows 100,000,000,000, cert ops/bytes exact).
- **W90 prep reductions**: prep 1,952.862 → 1,632.807 s (0.8361x; -320.1 s);
  lift 526.005 → 384.674 s (0.7313x): `count` 57.268 → 10.145 s (0.177x),
  `route` 188.331 → 102.525 s (0.544x), `finish` 29.509 → 15.424 s (0.523x),
  `sort` 152.110 → 152.764 s (flat), `expand` 87.867 → 91.265 s (1.0387x),
  `view` 10.920 → 12.551 s; `array_bound` 116,005,505,584 →
  116,072,376,880 B (+66.9 MB priced route batch/cell; W90 noted this at
  10 GB); slab complete/evictions/reloads unchanged (1/0/0). Parse columns
  483.576 → 400.173 s (0.8275x), `PFP_PARSE` phase sum 368.738 → 306.839 s;
  post-vocab finalize 189.019 → 93.255 s (0.4934x); vocabulary output bytes
  and hash identical, `payload_spool=0`. **Honest non-win:** vocab stage
  629.758 → 662.121 s (1.0514x) in this run; the stage's MemAvailable-derived
  grant was larger (660,200,862,720 vs 612,006,936,576 B), changing
  `groups/source_ranges` 7 → 6 and `source_pages` 23,775,511 → 23,775,527;
  vocab bytes/hash and `request_spool=49,501,774,200` are identical. The
  journal `identity` object equals W82's apart from scratch paths (hash
  fusion preserved identity exactly). W90's raw-fd buffer system-CPU win was
  measured at 10 GB; W92 does not isolate per-stage system CPU.
- **W70/W71/W72/W73/W74/W75 retained**: fragment v3 512/512 with m13 24-byte
  staging (direct m1 `block_count=0` replaces only m1 staging); lift expand
  91.265 s, team_sum 67, lanes_max 32 (waves 32,32,3), slab complete 1/0/0;
  W72 compact carries only 4,268,032 B; W73 list-transport fold, 0 spills,
  exact trailer; W74 FdCache fan-in 64/depth 2, block 7,680 B, credit
  503,316,480 B; W75 vocab `payload_spool=0` and root census 5.383 s.
- **W87 prototype and W78 token prototype**: W87 is lab-only
  (`lean/BandLocalFold.lean` + `band-local-core-w87/` receipt); no default
  product path change. W78 `xsa token-build`/`token-view` and
  `tokenizers 0.22.2` are in the binary/tree; product SXI2 output is
  byte-identical (`cmp_rc=0`, same pin/plan/ranges/trailer/columns); no
  Tier1/Tier2/container mutation.
- **Post-helper tail** 1,179.272 → 814.627 s (0.6908x), driven by assembly
  -361.799 s (direct m1), fold -3.16 s, hash +4.85 s, finish +2.36 s.

## 8. What is NOT claimed / residual blockers

1. **One-day still blocked**: full ordinary default pipeline is **8,549 s =
   1.2941x the 6,606 s budget** (W82 1.6806x, W76 1.9298x, W69 2.0462x);
   range-fragment portion is **6,916.193 s = 1.0470x**, prep 1,632.807 s =
   0.2472x, Wires+Run 4,271.662 s = 0.6466x budget, Route 1,730.174 s. The
   one-day wall is still ~1,943 s short; Route/Wires floors remain.
2. **W85 root encode/refine CPU trade**: Route max RSS fell 102.9 GiB but
   Route CPU rose 18.2% and root encode CPU rose 2.825x (release refaults);
   Route wall still improved (0.8570x). Not a regression in wall/RSS, but a
   real CPU/I/O trade reported.
3. **Timing deltas are shared-host observations**: W92 ran at load1
   5.86/281.29/17.28 vs W82 5.71/273.42/7.73 (W76 507.86). The deterministic
   counters, hashes, plan/ranges/trailer/columns, direct m1 checkpoint/dir and
   output bytes are exact and independently checked; wall/phase deltas are
   not a controlled speedup measurement.
4. **W92 vocab stage slower (629.8 → 662.1 s) and group count 7 → 6**:
   explained by the larger box MemAvailable-derived grant (660.2 vs 612.0 GB)
   at stage start; vocab bytes/hash/payload_spool exact. Not claimed as a
   W90 win at 100 GB.
5. **W91 mixed path not exercised at 100 GB**: all 512 ranges are oversize
   (retained 0), so the W84 all-oversize direct mode is active. W91 mixed
   deferred-mask code is present and was validated at 10 GB in W91; no
   100 GB mixed shape exists at this geometry.
6. **Range-partition caveat**: 401/512 boundaries differ from W37/M5 (plan
   identical W57/W47/W76/W82 `d2c1b61d…`); per-range canonical verify/convert
   applies exactly to the **111/111** matched ranges; all 512 pass standalone
   chunk selfcheck and are 512/512 SHA-identical to W47/W57/W82, and global
   parity is proven by `cmp_rc=0` and identical plan/ranges/trailer.
7. **W87/W78 prototype scope**: W87 is lab-only Lean/prototype receipt; no
   100 GB band-local run. Token-space index is independent of product SXI2;
   no A10/100 GB token run, emit/refresh-tier1 deferred; byte SXI2 unchanged.
8. **Inherited blockers unchanged**: Pile working-disk/repair-cap and one-day
   wall remain tracked; no production/default/Lean/Emender/Tier2/
   Architecture-B/token-view changes were made here; no push/merge; accepted
   artifacts untouched.

## 9. Verification, reproduce and artifacts

Run from the receipt root (or pass `--receipt .`):

```
python3 scripts/collect_evidence_w92.py
python3 scripts/build_metrics_w92.py
python3 scripts/verify_w92.py --arm /mnt/nvme1n1/erikg/w92/100g-default --receipt .
python3 scripts/verify_bundle.py \
  --root /tmp/w92-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-mxb9b2lx/bundle \
  --expected 439e50d86a5da74b25db8066fedb80d5ba85e5c2a4d8a5f7c44de639f4a3761f --name default
# optional chunk re-verification: scripts/verify_chunks_w92.sh
```

`logs/verification.txt`:
`W92_DEFAULT_FULL_100G_GATE_PASS identity=git263b5896+dirtyfalse+bundle439e50d8+binc5c64866
command=ordinary_default_no_private_env_flags pin=312958d1f52a4793 size=69146841904
rc=0 cmp_rc=0 geometry=groups512/workers256/lanes256 slots22104849 target16579293
wide=ACTIVE pool=team256 lookahead=L128/G3/bin513 paged=1 shared_plan=1 route_builds=1
jobs=10171 bands_in=1404 frontier_reserved=6898 frontier_peak=737 route_wall_s=1730.174
route_maxrss_kib=228048972 w85_release=mapped/window2GiB/refine_map/stage_out0
w60=compact+dictionary_typemeta columns_identical_w82=1 w68_lift_slab=complete1/evictions0/reloads0
w71_lift_expand=91.265s/expand_team_sum67/expand_lanes_max32 lift_total=384.674s
w75_vocab=payload_spool0/vocab662.121s root_census=5.383206s
w79_route=root_map1/rung128/lanes256/refine_map471/stage_out0/threads_min256
w80_view=census0.675s/root_workers8 w81_w89=tiles9988534/active_slots32/pipe512K/expand_threads256
w62_order=once10171/run0/rows100000000000 job_pipeline=1
one_expansion=checked512/primary_wires512/fallback0/position_reads0 row_expansions=1
w70_fragment=v3_512/512_m13_24B w84_w91_m1=mode_direct/direct30645581/seam511/dir490337472/block_count0
w72_carry=compact512/4268032B/no_duplicates
w73_fold=credit662933136384/workers16/spill0/list_transport
w74_fanin=fd_cache64/opens4179228/evictions4179164/hits1786794/block7680/credit503316480/depth2
chunks=369287/38403890676 raw=24185339204 contexts=512/512_text_at_calls0
journal=v4/chi-only/tail-v2/512_groups chunk_selfcheck=512/512
matched_verify=111/111 matched_convert=111/111 wall_full_s=8549 prep_s=1632.807
range_fragment_s=6916.193 wires_run_s=4271.662 vs_w82=0.7700x vs_w76=0.6706x
vs_w69=0.6325x vs_one_day=1.2941x maxrss_kib=470004080 pss_peak_kib=470303067
load_peak=281.29`.

- Identity: `identity/` (build log/time/cmd, version.json/stderr, xsa.sha256,
  MANIFEST-build.sha256, bundle path/sha/verify, guard, chi tools/selftest,
  git-head.txt, git-status-before.txt, pre-build host snapshots).
- Run/monitor logs: `logs/` (`command.sh`, arm-time/stdout/stderr/rc,
  start/end UTC+epoch, PIDs, sampler/pss scripts and TSV samples, waiter.log,
  load/mem/free/processes before/after, `stages.stderr`, `assemble.stderr`,
  `fold.stderr`, `journal.json`, `groups.ndjson`, `range-plan.txt`,
  `ranges.txt`, `errors.log`, `checkpoint.journal`, `columns.txt`,
  `columns-timing.json`, `fragment-v3.txt`, `direct-m1.txt`, `carries.txt`,
  `contexts.txt`, `chunks.txt`, `journal-checks.txt`, `disk-usage.txt`,
  `features-w84-w91.txt`, `source-markers-w84-w91.txt`,
  `default-fast-stack-guard.log`, `verification.txt`).
- Verification artifacts: `logs/verify/` (`index.sha256`, `index-size.txt`,
  `reference.sha256`, `cmp-rc.txt`, `cmp.txt`, `sha-time.txt`, `cmp-time.txt`,
  `chunk-selfcheck.txt/.time.txt/.rc`, `chi-file-sha256.txt`,
  `chi-file-sha256-check.txt`, `matched-ranges.txt`,
  `matched-w47-byte-identical.txt`, `chunk-verify-matched.txt/.rc`,
  `chunk-convert-matched.txt/.rc`, per-range `parallel/` evidence).
- Scripts: `scripts/` (`verify_w92.py`, `verify_chunks_w92.sh`,
  `build_metrics_w92.py`, `collect_evidence_w92.py`, `verify_bundle.py`,
  `chi_chunks_selfcheck.cpp`, `chi_chunks_selfcheck`,
  `chi_witness_chunks_test`, sha files).
- Metrics: `metrics/metrics.json`.
- Scratch preserved for inspection: `/mnt/nvme1n1/erikg/w92/100g-default`
  (scratch 301,769,645,294 B, output 69,146,841,904 B).
