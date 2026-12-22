# W118: fresh combined ordinary-default full 100 GB exact gate on merged main `98e291a1` — **PASS, one-day budget met**

Base: `main` `98e291a1b5c845bd2391dbcab01e8e6bff890934` ("receipt: W117 merged-main
pins exact; update roadmap and launch combined 100GB gate"), carrying the W113
baseline (`be7c7b37`, pin `312958d1…`, 7,761 s) plus the merged bounded-credit
lanes **W114** (Route K=3 stop-divergence histograms 12,336 B/lane, 2 B/posting
routing side array, fixed 384 MiB bounded tag window) and **W115** (bounded
1-bit key-group marker charged/refused at exact 707,355,168 B whole-pool /
2,763,107 B per-lane; `KEY_GROUP_MARKER_REFUSED`), and **W117** (per-parent
exact Route tag fallback inside the existing ~1 GiB credit;
`PFP_ROUTE_TAG_FALLBACK … action=exact`; no `tag_credit` refusal, no 2 GiB
credit, no credit increase). Isolated worktree; one writer; **no push/merge**.
Scope: one fresh clean release build and one full ordinary-default 100 GB byte
`xsa build` measurement with exact validation only; no token/XSTK2/A10/A10-plan
edits, no hidden flags or env opt-ins, no alternate product path, no guard
evasion, no Pile/serving/scale work, no 100 GB token build. Every build/run
used `env -i` with no `XSA_BUILD_*`, `PFP_*` or `ONE_EXPANSION_*` variables and
the unflagged ordinary command shape `xsa build RAW --docs-map MAP -T SCRATCH
-o OUT` (no `-v`, no `--pfp`, no `--range-native`, no `--expected-sha`, no
`--expected-size`).

## 0. Result in one paragraph

The freshly built clean release binary (`git 98e291a1`, `dirty=false`, source
`24c92d76…`, bundle `4eff945b…` / 49 files verified, binary `c09b69e8…`, guard
PASS, build 4:58.62, exit 0) completed the combined 100 GB gate with **`rc=0`**
in **6,144 s (1:42:24 epoch; GNU wall 1:42:23 = 6,143 s)**, producing the exact
canonical pin `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`,
size **69,146,841,904 B**, and external **`cmp_rc=0`** against the read-only
W113 reference and the W92 reference. Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
(50,180 B), ranges `ff8135c1d185cc62b5e49bab01bf5f4b93f19bb81422c9795079a2a118d2701d`
(58,852 B) and trailer `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
(2,305,821,176 B) are **byte-identical to W113 and W92**; all **512/512**
per-range `chi` files match the W113 recorded `groups.ndjson` hashes; all five
columns are SHA-256 identical to W113/W92; the journal is v4 / `complete` /
`chi-only` / tail-v2 with 512 groups, no spool/temp/group leftovers, only
`state/m1-direct.{ckpt,dir}`, **512/512 contexts `text_at_calls=0`**, and
direct final m1 streaming is active (`mode=direct`, `deferred_ranges=0`, 512×
`block_count=0`, 30,645,581 direct + 511 seam = 30,646,092 blocks, directory
490,337,472 B, peak reorder 1,782,011,540 B ≤ 4 GiB credit, exact CRC/FNV).

**W114/W117 credit validation PASS:** `stop_hist_unit = 3,158,016 B` (exactly
256 × 12,336 = approved cap; `stop_hist_recon=449`; `look_bytes=3,682,304`;
`look_stop=6,840,320`), configured Route credit **1,017,627,728 B ≤ approved
1,017,904,976 B** (277,248 B below; no 2 GiB), `credit_peak=970,230,768 B ≤
configured` (47,396,960 B below), `tag_peak=938,793,878 B ≤` remaining tag
budget `947,618,528 B` at the minimum configured credit (8,824,650 B below;
`look_stop+tag=945,634,198 B`). Every oversized parent took the **exact** W117
fallback: **47 `PFP_ROUTE_TAG_FALLBACK … action=exact`** lines
(`tag_parents=2,268`, `fallback_parents=47`, sum 2,315 = `refine_parents`;
`tag_windows=939`, `fallback_windows=47`, sum 986 = Route windows), including
the W116 parent 9 (1,804,343,303 postings / 3,608,686,606 B tag) and the
largest parent 214 (1,979,942,871 postings / 3,959,885,742 B tag); no
`PFP_ROUTE_REFINE_REFUSED`, no `kind=tag_credit`, no `kind=stop_hist_credit`.
**W115 marker validation PASS:** pool allocated **5,658,841,344 slots =
707,355,168 B = the exact whole-pool cap** (`per_lane_cap_bytes=2,763,107`,
`credit=charged_pool`), `job_pipeline` and `wires_run` marker peaks both
**707,355,168 B ≤ cap**, `marker_groups=130,002,559,268`,
`boundary_steps_replaced=88,026,868,340`, `seam_fast_jumps=48,096,951,942`, and
**no `KEY_GROUP_MARKER_REFUSED`**. Route build was **1,237.078 s vs W113
1,631.501 s (0.7582×, −394.4 s)** and Wires+Run session **3,307.664 s vs
4,619.210 s (0.7161×, −1,311.5 s)**; full wall **6,144 s vs W113 7,761 s
(0.7917×, −1,617 s)** and **0.9301× the 6,606 s one-day budget, 462 s
(7:42) under**. Pin/cmp/contexts/credits/marker all pass, so this measured
ordinary-default 100 GB gate **meets the one-day wall budget**. Shared-host
caveat: load1 first/peak/last 88.14/361.65/96.95, avg cores 94.26 (W113 79.58);
wall deltas are shared-host observations, not a controlled speedup.

## 1. Fresh clean default build and identity

Clean worktree at `98e291a1b5c845bd2391dbcab01e8e6bff890934` (`git status
--porcelain --untracked-files=no` empty before build; the receipt directory was
kept outside the worktree during the build so the manifest/version report
`dirty=false`). Isolated target `/tmp/w118-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w118-target-default \
  /usr/bin/time -v -o /tmp/w118-receipt/identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **4:58.62**
(user 542.18 s, sys 41.57 s, max RSS 3,706,068 KiB, exit 0;
`identity/build-default.time.txt`, `identity/build-default.log`,
`identity/build-default.rc`). Bundle:
`/tmp/w118-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-u563wdd0/bundle`
(`identity/bundle-path.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=98e291a1b5c845bd2391dbcab01e8e6bff890934 dirty=false source_sha256=24c92d76fdc9a24c74a862db0901f1acf547a52ff3258d8be8f1aa00040573f4 bundle=4eff945bc795afeb00963490ad6044cba1277921ff0ac96da80b30506497ea7a stage_hash_count=12` |
| binary SHA-256 | `c09b69e8e814df0bc1a8a6bf91ff5eb6e037f01e0f9a5c31d9b82dde7d2bb3cd` |
| bundle SHA-256 (MANIFEST) | `4eff945bc795afeb00963490ad6044cba1277921ff0ac96da80b30506497ea7a` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True`, `manifest_git {'dirty': False, 'sha': '98e291a1…'}` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| host at build start | 256 CPUs, Mem available 695,572 MB, load `81.04 81.43 121.47` (`identity/load-before-build.txt`, `free-before-build.txt`) |
| bound inputs before/after | raw `pile-head100.txt` 100,000,000,000 B; map `MANIFEST.json` 20,850 B / `seps.bin` 66,494,092 B; W113 reference 69,146,841,904 B — all size/mtime/inode **unchanged** (`identity/bound-inputs-before.txt`, `after.txt`, diff empty) |
| pre-run reference SHA | `312958d1f52a4793…` (`logs/verify/reference-w113-pre-run.sha256`, read-only) |

## 2. Ordinary default full 100 GB command and monitoring

Exact wrapper (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w118/100g-default` (nvme1 free 3,367,582,392,320 B before
launch):

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w118-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w118/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w118/100g-default/out/index
```

- No `XSA_BUILD_*`/`PFP_*`/`ONE_EXPANSION_*`, no `--pfp`, no `--range-native`,
  no `--expected-sha`, no `--expected-size`; `env -i`, `taskset -c 0-255`
  (`Cpus_allowed_list: 0-255` observed), `/usr/bin/time -v`.
- Detached under `setsid nohup` with a 60 s process/load/free sampler
  (**103 arm samples**; `logs/samples.tsv`), a 30 s `smaps_rollup` PSS sampler
  and a waiter (`logs/waiter.log`). **PSS sampler caveat:** the PSS sampler was
  started before `wrapper.pid` existed and its loop exited immediately;
  `logs/pss-samples.tsv` is header-only (`pss_samples=0`). PSS peak is
  therefore **not measured**; GNU max RSS and 60 s sampled RSS are recorded
  instead (see §8). PID table `logs/pids-captured.txt`: wrapper 589949,
  `/usr/bin/time` 589957, `xsa` 589958, samplers/waiter 589911/589912/589913;
  prep children observed `pfp_parse` (589963 then later PIDs), `pfp_lift`,
  `range_fragment` 618374 then 735907.
- Concurrency: `xsa` coordinator 1–3 threads (RSS peak 65,884 KiB); prep child
  32 threads (peak RSS 293,547,628 KiB); `range_fragment` 256 lanes/workers
  and up to **896 threads** sampled; `active_range_cap=32`; finish/assembly
  children observed.
- Inputs: raw `/mnt/nvme2n1/erikg/pile-head100.txt` 100,000,000,000 B (journal
  input SHA `de79fe96…`); map `/mnt/nvme2n1/erikg/pilemap100` (`seps.bin` SHA
  `daab7cf7…` in journal); read-only canonical reference
  `/mnt/nvme1n1/erikg/w113/100g-default/out/index` (69,146,841,904 B, SHA-256
  `312958d1…`), plus W92 reference for a second `cmp_rc=0`.
- Start `2026-12-22T00:23:05Z` (epoch 1797898985) -> end
  `2026-12-22T02:05:29Z` (epoch 1797905129); waiter done `02:05:48Z`. **No PID
  kill was issued**; no other W118 job ran concurrently
  (`logs/processes-before-arm.txt`, `after.txt`; no W118 process remains).

## 3. Exact result

- `rc=0`, GNU time `Exit status: 0`; `logs/arm-time.txt`: wall **1:42:23 (GNU
  6,143 s; epoch delta 6,144 s)**; user 527,763.52 s + sys 51,374.89 s =
  **579,138.41 CPU-s (94.26 avg cores; GNU 9426%)**, max RSS
  **454,034,976 KiB (~433.0 GiB)**; sampled `range_fragment` RSS peak
  **454,210,212 KiB**; prep child RSS peak 293,547,628 KiB; major/minor faults
  137,821,308 / 1,625,381,865; FS inputs/outputs 1,549,208,248 / 3,874,553,904.
  PSS peak not sampled (§2/§8).
- External `sha256sum`: `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (`logs/verify/index.sha256`), exact size **69,146,841,904 B**
  (`logs/verify/index-size.txt`).
- **External `cmp_rc=0`** against the W113 reference (`logs/verify/cmp-rc.txt`,
  empty `cmp.txt`) and against the W92 reference
  (`logs/verify/cmp-w92-rc.txt`, empty `cmp-w92.txt`); both reference SHA-256
  outputs are the same pin.
- Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
  (50,180 B), ranges `ff8135c1d185cc62b5e49bab01bf5f4b93f19bb81422c9795079a2a118d2701d`
  (58,852 B) and trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) are **byte-identical to W113 and W92**
  (`logs/verify/plan-ranges-trailer-compare-w113.txt`).
- Per-range chi parity: external SHA-256 over all **512/512** per-range `chi`
  files equals every W113 `groups.ndjson` record (`files=512 unique=512
  mismatches=0 bad=[]`; `logs/verify/chi-byte-identical-w113.txt`, all
  `byte_identical_w113=1`; total 369,287 chunks / 38,403,890,676 B, raw
  24,185,339,204 B).
- Columns: parse.u64 `0c8ee022…` (12,725,338,016 B), typemeta `6858f628…`
  (18,563,165,389 B), inverse `30ae91c2…` (12,725,338,016 B), histogram
  `d8bd9ad3…` (2,048 B), vocab `64bfd881…` (117,967,420,633 B) are
  **byte-identical to W113/W92** (`logs/columns.txt`, journal identity).
- Output + retained work: **139,788,438,685 B** (W113 139,788,371,610 B;
  +67,075 B logs/log layout); full scratch **301,769,715,215 B** (W113
  301,769,648,139 B; +67,076 B).

## 4. W114 stop-divergence and W117 per-parent fallback credit validation

Exact lines (`logs/stages.stderr`):

```
PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128 generations=3 bin_cap=513 parents=1653 passes=1653 stops=475 open_windows=3 gen_fallbacks=207 digit_fallbacks=1175 extra_decodes=26 max_children=257 look_bytes=3682304 stop_hist_unit=3158016 stop_hist_recon=449 tag_peak=938793878 tag_parents=2268 fallback_parents=47 tag_windows=939 fallback_windows=47
PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256 credit_budget_min=1017627728 credit_configured=1017627728 credit_peak=970230768 waves=210 max_wave=730 window=8 windows=986 max_window=8 extent_reserve_peak=2965191096 extent_credit=0 splits=2315 jobs=592640 log_events=32 fallback=0
```

| credit / fallback quantity | measured at 100 GB | approved bound / outcome |
|---|---:|---|
| stop-histogram unit (`stop_hist_unit`) | **3,158,016 B** = 256 × 12,336 | ≤ **3,158,016 B** — **PASS**, charged; no `kind=stop_hist_credit` |
| stop-histogram reconstructions (`stop_hist_recon`) | **449** | replaces 449 of 475 stop decodes; `extra_decodes` 475 → **26** (449 + 26 = 475) |
| lookahead lane state (`look_bytes`) | **3,682,304 B** (identical to W113) | inside configured credit |
| charged look+stop (`look_stop_unit`) | **6,840,320 B** = 3,682,304 + 3,158,016 | ≤ budget |
| configured Route credit (`credit_configured` / `credit_budget_min`) | **1,017,627,728 B** | ≤ **1,017,904,976 B** approved ceiling (**277,248 B below**; no 2 GiB) — **PASS** |
| Route `credit_peak` | **970,230,768 B** | ≤ configured (47,396,960 B below) — **PASS** |
| tag reserve (`tag_reserve` = encoder floor 57,568 + window growth floor 63,111,312) | **63,168,880 B** | unchanged W117 formula |
| tag budget at minimum configured credit (`credit_budget_min − look_stop − tag_reserve`) | **947,618,528 B** | per-window line `budget` ≈ 947,693k–947,710k |
| enabled tag-arena high-water (`tag_peak`) | **938,793,878 B** | ≤ 947,618,528 B (**8,824,650 B below**) — **PASS**; no overrun |
| 2 B/posting side array | **2,268 tag parents** / **939 tag windows** enabled | charged inside the same configured credit |
| oversized parents | **47 `PFP_ROUTE_TAG_FALLBACK … action=exact`** / **47 fallback windows**; `used=0`, no tag writes or arena allocation | **exact fallback**; **no `kind=tag_credit` refusal**, no `PFP_ROUTE_REFINE_REFUSED` |
| fallback coverage | sum **38,650,172,013 postings** = **22.29%** of `refine_write_offsets` 173,378,553,358; max parent **214**: 1,979,942,871 postings / 3,959,885,742 B tag | W117 threshold 473,855,056 postings (`947,710,112 / 2`); W116 parent 9 (1,804,343,303 postings / 3,608,686,606 B tag) also exact fallback |
| parent accounting identity | `tag_parents 2,268 + fallback_parents 47 = 2,315 = refine_parents` | exact |
| window accounting identity | `tag_windows 939 + fallback_windows 47 = 986 = PFP_ROUTE_PARALLEL windows` | exact |

All 47 fallback lines carry `action=exact` (`logs/features-w92-w117.txt`,
`logs/stages.stderr`; `metrics/w117_tag_fallback`). The W114 bounded tag window
changed internal Route geometry vs W113: windows 471 → **986**, encode batches
471 → **986**, `refine_encode_map_out_peak` 4,992,909,080 → **2,965,191,096**,
`refine_decode_chunk_passes` 2,790 → **2,341** (−449 = `stop_hist_recon`),
`refine_decode_chunk_tasks` 3,211,566 → **2,695,123**, `census_bytes`
625,597,046,982 → **539,841,283,280** and `census_posting_bytes`
348,821,989,184 → **268,898,534,472** (the 449 removed second stop decodes),
and intermediate posting wire extent/peak 162,447,153,728 → **162,332,327,000**.
`refine_write_offsets` / `refined_offsets` **173,378,553,358**, `root_offsets`
**84,966,237,833**, `refine_parents=2315`, `refine_steps=11566`,
`refine_splits=2315`, `refine_unary=0`, `refine_keep=0`, `final_bands=10171`,
`max_depth=555`, `root_buckets=36590`, `splits=2315`, `jobs=592640` are exact
vs W113; the final plan/ranges/trailer/output are byte-identical. Internal
Route scratch `Layout` offsets changed the construction `output_digest`
(`3c74a2c215cafb2a` vs `0e3a032404dd88cb`) and directory digest
(`308d37389831c485` vs `667bf1b005d9a256`); `input_digest
d9dca07f85c650b5` and `order_digest 3cf0bac23a46196d` are unchanged, and the
final product bytes are exact (`metrics/compare-w113.json`).

## 5. W115 key-group marker validation at 100 GB

Exact lines (`logs/stages.stderr`):

```
KEY_GROUP_MARKER path=pool slots=5658841344 bytes=707355168 cap_bytes=707355168 cap_slots=5658841344 per_lane_cap_bytes=2763107 credit=charged_pool
KEY_GROUP_MARKER tag=job_pipeline lane_buffers=0 pool_buffers=1 live_bytes=707355168 peak_bytes=707355168 alloc_calls=1 marker_groups=130002559268 boundary_steps_replaced=88026868340 seam_fast_jumps=48096951942 cap_per_lane_bytes=2763107 cap_pool_bytes=707355168 cap_per_lane_slots=22104849 cap_pool_slots=5658841344 bits_per_slot=1
KEY_GROUP_MARKER tag=wires_run lane_buffers=0 pool_buffers=0 live_bytes=0 peak_bytes=707355168 alloc_calls=1 marker_groups=130002559268 boundary_steps_replaced=88026868340 seam_fast_jumps=48096951942 cap_per_lane_bytes=2763107 cap_pool_bytes=707355168 cap_per_lane_slots=22104849 cap_pool_slots=5658841344 bits_per_slot=1
```

- Pool: **5,658,841,344 slots** (256 × 22,104,849) = **707,355,168 B**, exactly
  the approved whole-pool cap; per-lane cap 2,763,107 B; `credit=charged_pool`;
  `RANGE_FRAG_JOB_PIPELINE` reports `key_group_marker_pool_bytes=707355168
  key_group_marker_peak_bytes=707355168`.
- Peak across all tags: **707,355,168 B ≤ 707,355,168 B cap** — **PASS**, no
  per-lane byte-rounding overage, no `KEY_GROUP_MARKER_REFUSED`.
- Deterministic marker work: `marker_groups=130,002,559,268`,
  `boundary_steps_replaced=88,026,868,340`, `seam_fast_jumps=48,096,951,942`;
  `alloc_calls=1`. `wires_run` final `live_bytes=0` (released), peak retained
  as cap. W115 marker consumption in GridAccum/expand/plan_direct_tiles leaves
  every `ONE_EXPANSION_GRID` deterministic field identical to W113 (verified
  base-vs-candidate at 10 GB in W115 and now at 100 GB; §6).

## 6. Default geometry, policy, Wires+Run and contract evidence

Raw lines are in `logs/stages.stderr`, `logs/errors.log`,
`logs/assemble.stderr`, `logs/fold.stderr`, `logs/features-w92-w117.txt`,
`logs/source-markers-w84-w117.txt`, `logs/journal.json`, `logs/groups.ndjson`,
`logs/contexts.txt`, `logs/chunks.txt`, `logs/journal-checks.txt`,
`logs/columns.txt`, `logs/fragment-v3.txt`, `logs/direct-m1.txt`,
`logs/carries.txt`, `logs/disk-usage.txt`,
`logs/verify/plan-ranges-trailer-compare-w113.txt`.

- **Geometry / capacity (unchanged):** `RANGE_NATIVE_PLAN_CAPACITY workers=256
  descriptors=84966237833 grant=1073741824 slots=22105725
  requested_target=100000000 capacity_target=16579293 target=16579293
  action=clamp`; `RANGE_NATIVE_POOL lanes=256 slot_cap=22104849
  total_slot_capacity=5658841344 ... posting_extent=162332327000 posting_ram=0
  grant_per_lane=1073741824 workers=256 key_group_marker_bytes_per_lane=2763107
  total_key_group_marker_bytes=707355168`; `RANGE_NATIVE_CAPACITY
  slots=22104849 ... budget_bytes=1073741819 workers=256
  key_group_marker_bytes=2763107 key_group_marker_slots=22104849`.
- **Wide-lane / paged construction / lookahead / directory:**
  `PFP_WIDE_LANE_POLICY version=1 mode=one_thread_per_lane ... pool_lanes=256
  default_activation=ACTIVE`; `PFP_ROUTE_CONSTRUCTION phase=final
  magic=XRCONS01 mode=wave bands_in=1404 bands_out=10171 team=256
  frontier_reserved=6898 frontier_peak=737 wave_peak=737 cache_pages=6
  window_credit_bytes=7888896 work_required_bytes=48090720
  bounded_floor_bytes=57083216 lexical_order=1`; `PFP_ROUTE_DIRECTORY
  phase=publish ... bands=10171 team=256 pages=159 page_bytes=1314816
  digest=308d37389831c485`; `... phase=final ... plan_builds=1 plan_adopts=256
  plan_jobs=10171 plan_from_bands=1 digest=308d37389831c485`;
  `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=10171
  slots=22104849 publishes=1 resident_bytes=0 scans=0 exact=0`; exactly one
  `RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=1237.078430
  cpu_s=144513.948141 maxrss_kib=224917080` and
  `RANGE_FRAG_ROUTE_PHASES view_s=159.566433 route_s=1077.017428
  root_census_s=5.545459 root_encode_s=289.934106 refine_s=772.868711
  refine_decode_s=455.772669 refine_encode_s=294.276974 refine_parents=2315
  refine_steps=11566 refine_splits=2315 refined_offsets=173378553358
  root_offsets=84966237833 final_bands=10171 max_depth=555 workers=256
  grant=1073741824 maxrss_kib=224917080 pss_file_kib=219111973`.
- **W111/W114 Route occupancy:** `PFP_ROUTE_OCCUPANCY team=256
  root_encode_lanes=256 root_encode_enc_type=128 root_encode_cpu_s=20605.512788
  root_encode_wall_s=289.934106 root_encode_avg_cores=71.07
  root_counted_lane_min=224908794 root_counted_lane_max=392573654 ...
  refine_decode_cpu_s=75640.032886 refine_decode_wall_s=455.772669
  refine_decode_avg_cores=165.96 refine_encode_cpu_s=26488.796735
  refine_encode_wall_s=294.276974 refine_encode_avg_cores=90.01
  refine_encode_batches=986 refine_encode_threads_min=256 refine_waves_min=1
  refine_waves_singletons=204 refine_encode_direct=0
  refine_decode_chunk_passes=2341 refine_decode_chunk_tasks=2695123
  refine_encode_stage_batches=986 refine_encode_stage_out_peak=0
  root_encode_map=1 refine_encode_map_batches=986
  refine_encode_map_out_peak=2965191096`.
- **Prep / View / dictionary census (W112/W60/W68/W75/W80):**
  `PFP_PARSE occurrences=3181334488 words=2062573925
  owned_offsets=84966237833 naming=msd_radix workers=32 root_workers=8`;
  two `PFP_ID_PARSE` records (32 workers, root_workers=8);
  `PFP_LIFT_TIME view=9.081 count=10.326 plan=0.000 route=16.883 sort=60.253
  expand=26.452 finish=5.567 total=128.563 waves=1 team_sum=32
  expand_team_sum=32 expand_lanes_max=32 ranges=32 slots=3074358816
  extent=3074358816 workers=32` (single `PFP_LIFT_LANES` line, 32 ranges);
  `PFP_LIFT lower=3181334488 upper=102360138 words=98154385 ranges=32
  slots=3074358816 counted=3074358816 routed=3074358816 ordered=3074358816
  shared_groups=16270772 ranks=3181334488 posting_bytes=49189741056
  array_bound=116139485744 lower_resident_bytes=12725338016
  slab_pages=6213544 slab_pages_needed=6213544 slab_complete=1
  slab_evictions=0 slab_reloads=0`; `PFP_VOCAB_BUCKETS k=2062573925
  bytes=117967420633 source_ranges=32 target_ranges=1
  source_pages=23775556 source_bytes=97384675328 fragments=2062573925
  request_spool=49501774200 payload_spool=0 block=1048576 workers=32 groups=32`;
  `PFP_VOCAB ... sha=64bfd881…` exact; `PFP_VIEW_PHASES ... census_s=1.305127
  scatter_s=54.053727 plcp_s=95.504231 rmq_s=2.002526 total_s=152.866527
  maxrss_kib=218175664 pss_file_kib=218369018 vm_hwm_kib=218507408`;
  `PFP_VIEW_SCRATCH scratch_bytes=74363693677 stride_bytes=0
  input_parse_bytes=12725338016 input_vocab_bytes=117967420633`;
  `PFP_RADIX w=555 buckets=247681 ranges=10171 ... dictionary=2062573925
  census_bytes=539841283280 census_posting_bytes=268898534472
  root_offsets=84966237833 root_census_s=5.545459 max_depth_used=555
  multiword_buckets=0 target=16579293`.
- **Wires+Run / occupancy / grid / expand / sink / pipeblock / m1:**
  `RANGE_FRAG_JOB_PIPELINE jobs=10171 ranges=512 order_calls=10171
  order_desc=84966237833 expand_rows=100000000000 rows=100000000000
  tiles=9988534 order_s=115313.098233 grid_s=96785.237190
  tile_plan_s=170.515878 expand_s=299042.783311 sink_s=85856.690652
  scan_wall_sum=27170.020681 emit_wall_sum=95448.132254 pool_cap=5658841344
  peak_retained_slots=5652763964 boundary_probes=511 boundary_desc=5050134714
  phase_jobs=10171 phase_m11=490337464 pipe_block_s=85279.170035
  cat_wait_s=4627.699687 drain_wait_s=43756.357720 merge_s=8.410968
  key_group_marker_pool_bytes=707355168 key_group_marker_peak_bytes=707355168`;
  `RANGE_FRAG_OVERLAP_PHASES schedule=lpt stream_wall_s=3211.200193 ...
  proc_cpu_s=353982.013898 child_cpu_s=50390.279236
  total_cpu_s=404372.293134 avg_cores=125.925594 lane_occupancy=0.621983
  emit_before_all_scans=508 pending_peak=47 ready_queue_peak=22 credit_hits=0
  scan_inflight_peak=256 ready_credit=256 scan_window=256 job_pipeline=1
  order_workers=256 expand_threads=256 active_range_cap=32`;
  `ONE_EXPANSION_GRID enabled=1 ranges=512 checked=512 fallback=0
  primary_wires=512 exact_jobs=0 exact_desc=0 exact_mass=0
  rows=100000000001 local_runs=31381597779 closed_runs=31381597694
  ownership=1 m11_samples_seed=490337464 view_ops=30535786393
  position_reads=0 ... order_cached=82903663908
  order_monotonic_checks=84966227662 run_seam_calls=65001279634
  run_position_reads=57488 ... sweep_witness_raises=32176699981
  grid_cpu_s=96785.237190 cert_ops=2589075429 cert_bytes=6362668980
  cert_cpu_s=2584.131184` (every deterministic `ONE_EXPANSION_GRID` field is
  identical to W113/W115 base); `RANGE_FRAG_WIRES ranges=512
  runs=31381597694 fresh=426 open=85 wires_s=3293.602015`;
  `RANGE_FRAG_RUN ranges=512 lanes=256 rows=100000000000 order_calls=0
  order_desc=0 expand_rows=100000000000 wall_s=3211.200193`;
  `RANGE_FRAG_SESSION_PHASES plan_s=31.617172 wires_s=3307.664122
  run_s=0.000028 session_wall_s=4582.194312`; 512
  `ONE_EXPANSION_WRITER`/`ONE_EXPANSION_CHUNK_MERGE` totals exact
  (events=31,381,597,694, ordinary=24,185,279,296, deferred=59,905, finish=3,
  total=24,185,339,204); 512 scans all `retained=0 overlap=1 job_pipeline=1`.
  `RANGE_FRAG_RETAIN retained_ranges=0 nonretained_ranges=512`;
  `RANGE_FRAG_WIRES_PHASES retained_scan_s=0.000000 replay_s=0.000000`.
- **Direct final m1 / fragment v3 / compact carry / fold / assembly:** all 512
  fragments `XSBFRG01` version 3, `block_count=0` (sum 0),
  `fragment_bytes=24,881,763,864`, `m11_count=490,337,464`,
  `m12_count=30,646,092`, `m13_count=862,898,581`;
  `RANGE_FRAG_M1_DIRECT mode=direct ranges=512 runs=31381597694
  blocks=30646092 direct_blocks=30645581 seam_blocks=511
  payload_bytes=29247940928 directory_bytes=490337472 reorder_window=64
  reorder_credit=4294967296 peak_reorder_bytes=1782011540
  peak_reorder_ranges=20 deferred_ranges=0 m1_crc=3141219059
  directory_fnv=13180333119927279906`; `state/m1-direct.ckpt` 96 B
  (`checksum_ok=1`) + `state/m1-direct.dir` 490,337,472 B (16 B/block);
  `RANGE_FRAG_M1_ADOPT`/`BOUNDARY_CONCAT_PROFILE`/`BOUNDARY_ASSEMBLE_PROFILE`
  exact vs W113; 512 compact carries only (`carry.<g>`, 8,336 B,
  total 4,268,032 B, no `full.*`/`chi-carry`/`writer-carry`);
  `REPAIR_LEDGER where=wires mode=compact policy=compact-chi-only
  repairs=88726 max_local=240 digest=889885cd75a7d976`; `RANGE_FOLD_TRANSPORT
  tails=512 source=list argv_tail_paths=0 argv_bytes=331
  credit_bytes=571829723136`; `BALANCED_FOLD shards=512 merges=511
  rows=100000000001 acc_bytes=4252773328
  acc_sha256=534ad2831d929e519cdfbb8acbc49b52528c1f2f3ababc2269bfe7eeed1d5473
  workers_cap=16 workers_used=16 acc_heap_bytes=18916134208
  credit_bytes=571829723136 resident_peak_bytes=19318964328 spill_files=0
  spill_files_deleted=0 spill_bytes=0 spill_bytes_read=0 spill_peak_bytes=0`;
  `RANGE_FOLD tails=512 ... bytes=2305821176 contract=xsa-range-tail-v2
  workers_used=16 spill_files=0`; trailer byte-identical; assembly
  `XSA_CHI_CHUNK_MERGE fragments=512 chunks=369287 ranges=64 windows=32768
  max_active=512 max_block_bytes=7680 cursor_buffer_credit_bytes=503316480
  budget_bytes=1006632960 reader_files=512 reader_fds=64 fd_cache_max=64
  fd_cache_opens=4179422 fd_cache_evictions=4179358 fd_cache_hits=1417313
  fanin_limit=64 max_tree_fanin=64 max_tree_depth=2`;
  `XSA_CHI_UNION_EXTERNAL reason=auto_raw_exceeds_grant
  fragments=512 runs=512 ranges=64 raw=24185339204 distinct=24185339204
  duplicates=0 ...`; `SXI2_PASS bytes=69146841904 lite=1 members=10`;
  `RANGE_FRAG_ASSEMBLE_PHASES assemble_s=148.053689 ranges=512
  bytes=69146841904`.
- **Contexts / journal / leftovers:** 512/512 `context.stderr` contain one
  `SIDEBAND_TIME` and `text_at_calls=0`; `journal.format=xsa-range-fragment-v4`,
  `state=complete`, `ranges=512`, `writer_mode=chi-only`,
  `tail_contract=xsa-range-tail-v2`, `groups.count=512`; zero files matching
  `rows.*`, `sideband.*`, `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`,
  `*.tmp`, `*.temp`, `*.tmp-range-fragment`, `.route-dir-*`, `fold.spill.*`;
  `state/` only `m1-direct.ckpt`/`m1-direct.dir`; range scratch dirs empty; no
  `group` artifact (`logs/journal-checks.txt`).
- **W114/W117/W115 source markers** present in the built tree and bundle:
  `STOP_HIST_K=3`, `kind=stop_hist_credit`, `ROUTE_TAG_WINDOW_BYTES=U(384)<<20`,
  `PFP_ROUTE_TAG_FALLBACK`, `tag_reserve`, `GROUP_MARKER_MAX_BYTES_POOL=707355168ULL`,
  `GROUP_MARKER_MAX_BYTES_PER_LANE=2763107ULL`,
  `GROUP_MARKER_MAX_SLOTS_POOL=5658841344ULL`, `KEY_GROUP_MARKER_REFUSED`,
  `KEY_GROUP_MARKER path=pool`, `GroupMarker`, `key_group_marker_pool_bytes`,
  `key_group_marker_peak_bytes`, and `key_group_marker_test.cpp`
  `KEY_GROUP_MARKER_TEST_PASS` (`logs/source-markers-w84-w117.txt`; 57 marker
  groups all `present=1`).

## 7. Phase timings and comparison vs W113 / W109 / W92

All timings from `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, `logs/errors.log`, GNU time and file mtimes
(`metrics/metrics.json`, `metrics/compare-w113.json`).

| stage | W92 | W109 | W113 | W118 | W118/W113 |
|---|---:|---:|---:|---:|---:|
| GNU wall (epoch Δ) | 8,549 s (2:22:29) | 7,839 s (2:10:39) | 7,761 s (2:09:20) | **6,144 s (1:42:24 epoch; GNU 6,143 s = 1:42:23)** | **0.7917× (−1,617 s)** |
| CPU user+sys / avg cores | 854,093.53 s / 99.91 | 737,474.18 s / 94.08 | 617,632.71 s / 79.58 | **579,138.41 s / 94.26** | 0.9377× / higher occupancy |
| GNU max RSS KiB | 470,004,080 | 464,202,224 | 463,329,628 | **454,034,976** (sampled RSS 454,210,212) | 0.9799× |
| PSS peak KiB | 470,303,067 | 464,351,709 | 463,658,367 | **not sampled (PSS sampler startup miss)** | — |
| full prep (`start → helper`) | 1,632.807 s | 1,379.624 s | 988.663 s | **1,129.233 s** | 1.1422× (+140.6 s) |
| — parse columns | 400.173 s | 391.574 s | 353.937 s | **522.641 s** | 1.4766× (+168.7 s; high early load) |
| — id-parse / lift / inverse | 477.258 s (lift 384.674) | 364.261 s (293.005) | 201.380 s (145.789) | **176.724 s (lift 128.563)** | 0.8776× (lift 0.8816×) |
| — vocab | 662.121 s | 518.304 s | 336.476 s | **328.229 s** | 0.9755× (−8.2 s) |
| — post-vocab finalize | 93.255 s | 105.485 s | 96.870 s | **101.639 s** | 1.0492× (+4.8 s) |
| range-fragment portion | 6,916.193 s | 6,459.376 s | 6,772.337 s | **5,014.767 s** | **0.7405× (−1,757.6 s)** |
| — helper run-native | 6,101.566 s | 6,075.057 s | 6,347.614 s | **4,615.131 s** | 0.7271× (−1,732.5 s) |
| — View (`PFP_VIEW_PHASES`) | 179.379 s | 149.976 s | 155.672 s | **152.867 s** | 0.9820× (−2.8 s) |
| — Route build (`builds=1`) | 1,730.174 s | 1,836.175 s | 1,631.501 s | **1,237.078 s** | **0.7582× (−394.4 s)** |
| — plan phase | 38.886 s | 52.172 s | 42.746 s | **31.615 s** | 0.7396× (−11.1 s) |
| — Wires+Run session | 4,271.662 s | 4,123.393 s | 4,619.210 s | **3,307.664 s** | **0.7161× (−1,311.5 s)** |
| — overlap stream wall | 4,121.631 s | 3,980.341 s | 4,495.681 s | **3,211.200 s** | 0.7143× (−1,284.5 s) |
| post-helper tail | 814.627 s | 384.319 s | 424.723 s | **399.636 s** | 0.9409× (−25.1 s) |
| — helper exit wait | 10.678 s | 12.505 s | 14.924 s | **14.564 s** | — |
| — fold | 286.412 s | 193.805 s | 192.267 s | **177.946 s** | 0.9255× (−14.3 s) |
| — gap fold → assemble | 6.070 s | 12.576 s | 8.524 s | **9.149 s** | — |
| — assembly | 361.139 s | 115.166 s | 153.074 s | **148.060 s** | 0.9672× (−5.0 s) |
| — hash (producer container SHA-256) | 52.752 s | 51.176 s | 55.970 s | **50.754 s** | 0.9068× (−5.2 s) |
| — group journal / emit receipt | 47.715 s | 0.002 s | 0.002 s | **0.003 s** | W108 stamp reuse |
| — finish / publish check | 49.862 s | 0.007 s | 0.006 s | **0.006 s** | W108 stamp reuse |
| work disk (`range-fragment`) | 70,641,525,904 B | 70,641,529,426 B | 70,641,529,706 B | **70,641,596,781 B** | +67,075 B logs |
| output | 69,146,841,904 B | same | same | **69,146,841,904 B** | exact pin |
| fragments | 24,881,763,864 B | same | same | **24,881,763,864 B** | identical |
| columns total | 161,981,264,102 B | same | same | **161,981,264,102 B** | identical |
| load1 first/peak/last | 5.86 / 281.29 / 17.28 | 11.16 / 357.14 / 20.33 | 42.25 / 303.38 / 89.22 | **88.14 / 361.65 / 96.95** | heavier first/peak |

**One-day budget:** `6,606 s`; W118 wall **6,144 s = 0.9301×, gap −462 s
(7:42 under)**. W113 7,761 s (0.7917× vs W113, −1,617 s), W109 7,839 s
(0.7838×, −1,695 s), W92 8,549 s (0.7187×, −2,405 s), W82 11,102 s (0.5534×,
−4,958 s), W76 12,748 s (0.4820×, −6,604 s), W69 13,517 s (0.4545×, −7,373 s).
**The measured ordinary-default 100 GB gate meets the 6,606 s one-day budget;
all pin/cmp/contexts/credit/marker gates pass.** No controlled-speedup claim.

**Measured stage effects (shared-host observations):**

- **W114/W117 Route:** build **1,237.078 s vs 1,631.501 s (0.7582×, −394.4 s)**
  with Route CPU **144,513.95 vs 189,202.78 s (−23.6%)**, refine decode
  **455.773 vs 504.295 s**, refine encode **294.277 vs 667.791 s** (W114
  stop-hist removed 449 second decodes; W114 tag arena used for 2,268 parents;
  W117 exact fallback for 47 oversized parents covering 22.29% of postings),
  refine **772.869 vs 1,190.625 s**. Root encode **289.934 vs 260.804 s**
  (+29.1 s) and root census **5.545 vs 5.087 s**; `windows` 471 → 986,
  `refine_encode_batches` 471 → 986, `map_out_peak` 4,992,909,080 →
  2,965,191,096. All Route semantic counters/geometry exact; final plan/output
  byte-identical.
- **W115 Wires+Run marker:** every `ONE_EXPANSION_GRID` deterministic field is
  identical to W113; marker peak exactly 707,355,168 B cap; marker work
  `marker_groups=130,002,559,268`, `boundary_steps_replaced=88,026,868,340`,
  `seam_fast_jumps=48,096,951,942`. Wires+Run session **3,307.664 vs
  4,619.210 s (0.7161×, −1,311.5 s)**; grid_s **96,785.24 vs 163,244.81 s
  (−40.7%)**, expand_s **299,042.78 vs 576,853.66 s (−48.2%)**, sink_s
  **85,856.69 vs 125,583.58 s**, pipe_block_s **85,279.17 vs 242,202.99 s**,
  order_s **115,313.10 vs 129,832.02 s**, drain_wait **43,756.36 vs
  81,622.07 s**. Total overlap CPU **404,372.29 vs 398,794.11 s (+1.4%)**
  with `avg_cores` **125.93 vs 88.71** and `lane_occupancy` **0.622 vs 0.760**
  — wall savings are partly shared-host occupancy; deterministic grid/order/
  expansion/chi/m1/contexts/output bytes are exact.
- **Prep:** prep **1,129.233 vs 988.663 s (+140.6 s, 1.1422×)** driven by
  parse columns **522.641 vs 353.937 s (+168.7 s, 1.4766×)** under early-run
  host load (load1 ~88–361; W113 load 42–303); other prep phases faster or
  neutral: id/lift/inverse 176.724 vs 201.380 s, lift internal 128.563 vs
  145.789 s, vocab 328.229 vs 336.476 s, finalize 101.639 vs 96.870 s. All
  prep counters/columns exact.
- **Tail:** fold 177.946 vs 192.267 s; assembly 148.060 vs 153.074 s; hash
  50.754 vs 55.970 s; post-tail 399.636 vs 424.723 s; W108 stamp reuse keeps
  group_journal 0.003 s and finish 0.006 s.

**Contention caveat (honest):** W118 ran with sampled load1 first/peak/last
**88.14 / 361.65 / 96.95** vs W113 **42.25 / 303.38 / 89.22** (W109
11.16/357.14/20.33; W92 5.86/281.29/17.28). Total average cores **94.26** vs
W113 79.58 and W109 94.08. Other users' jobs were visible in
`processes-before-arm.txt` and load samples; no W118-controllable job ran
concurrently. Wall/CPU deltas are shared-host observations, not a controlled
speedup measurement; all pins, plans, ranges, trailer, chi hashes, columns,
counters, contexts and output bytes are exact and independently checked.

## 8. Disk and host

- Work disk at end (`work/range-fragment`): **70,641,596,781 B**: `full`
  42,658,290,036 B (`chi` 38,403,890,676 B + tails + writer logs),
  `fragments` 24,881,763,864 B (v3, `block_count=0`), `wires`
  299,545,120 B, `carries` 4,268,032 B (512 × 8,336 B compact only),
  `trailer` 2,305,821,176 B, `logs` 668,094 B, `state` 490,337,568 B
  (`m1-direct.ckpt` 96 B + `m1-direct.dir` 490,337,472 B).
- Output `out/index` **69,146,841,904 B**; retained work + output
  **139,788,438,685 B**; full scratch including columns (161,981,264,102 B)
  **301,769,715,215 B**.
- Host before arm: Mem available **703,495 MB** of 1,031,835 MB; free
  `/mnt/nvme1n1` **3,367,582,392,320 B**, `/mnt/nvme2n1`
  **5,195,687,780,352 B**, load `88.64 84.60 111.34`. During arm: free
  `/mnt/nvme1n1` min sampled **2,863,134,048,256 B** (after
  **3,065,797,283,840 B**; last sample 3,065,797,361,664 B); `/mnt/nvme2n1`
  min sampled **5,195,680,665,600 B** (after **5,195,680,456,704 B**). After
  arm: load `74.86 85.85 125.57`, Mem available **681,953 MB**, swap 8,191 MB
  full (untouched). No swap use.
- **PSS/RSS note:** The 30 s PSS sampler exited at startup before
  `wrapper.pid` existed (our sampler ordering bug), so `pss-samples.tsv` has 0
  data rows and **PSS peak is not available** for W118. Recorded RSS: GNU
  `Maximum resident set size` **454,034,976 KiB** (~433.0 GiB), 60 s sampled
  `range_fragment` RSS peak **454,210,212 KiB**, prep child RSS peak
  **293,547,628 KiB**, `xsa` peak 65,884 KiB, sampled `range_fragment` threads
  peak **896**. This is a harness evidence gap, not a gate failure; no PSS
  value is claimed.

## 9. Findings, differences, non-claims and residual risks

1. **All exact gates PASS:** `rc=0`, pin `312958d1…` / 69,146,841,904 B,
   external `cmp_rc=0` vs W113 and W92, plan `d2c1b61d…` / ranges
   `ff8135c1…` / trailer `ad23d48b…` byte-identical, 512/512 chi hashes,
   512/512 contexts `text_at_calls=0`, journal v4/complete/chi-only/tail-v2/
   512 groups, no spool/temp/group leftovers, direct m1 exact, 372
   deterministic fields checked vs W113 with **0 unexpected differences**
   (`metrics/compare-w113.json`).
2. **W114 stop-hist credit PASS:** `stop_hist_unit=3,158,016 B` exactly at the
   approved cap (no headroom; larger geometry would hard-refuse by design);
   `stop_hist_recon=449`, `extra_decodes` 475 → 26; no `stop_hist_credit`
   refusal; configured Route credit **1,017,627,728 B ≤ 1,017,904,976 B** (no
   2 GiB, 277,248 B margin).
3. **W117 exact fallback PASS:** no `tag_credit` refusal; **47** oversized
   parents (2.0% of 2,315 parents) covering **22.29%** of postings took
   `action=exact`, including W116's 1,804,343,303-posting parent and a larger
   1,979,942,871-posting parent; `tag_peak=938,793,878 B` below the remaining
   tag budget (947,618,528 B); `credit_peak=970,230,768 B` below the
   configured credit. W117's ~1% postings projection was exceeded (47 parents
   vs projected single oversized parent), yet Route still completed faster
   than W113 under a busy host; the fallback is exact and credit-safe.
4. **W115 marker PASS:** pool 5,658,841,344 slots = **707,355,168 B exactly at
   the cap** (no headroom; larger geometry would refuse by design); both
   `job_pipeline` and `wires_run` peaks 707,355,168 B ≤ cap; no
   `KEY_GROUP_MARKER_REFUSED`; every `ONE_EXPANSION_GRID` deterministic field
   matches W113.
5. **Expected deterministic changes vs W113** (documented, not failures):
   W114 stop-histogram reconstruction removes 449 second stop decodes
   (`refine_decode_chunk_passes` 2790→2341, tasks 3,211,566→2,695,123,
   `census_bytes` 625,597,046,982→539,841,283,280, `census_posting_bytes`
   348,821,989,184→268,898,534,472, `extra_decodes` 475→26,
   `stop_hist_recon=449`); W114 bounded tag window changes Route windows
   471→986 and encode batches 471→986 (`map_out_peak` 4,992,909,080→
   2,965,191,096); W117 fallback/W114 layout changes intermediate
   `posting_extent`/`posting_peak` 162,447,153,728→162,332,327,000 and
   internal Route layout digests (construction output `3c74a2c215cafb2a`,
   directory `308d37389831c485`; input/order digests unchanged), while final
   plan/ranges/trailer/pin are byte-identical. Vocab source page/byte
   accounting 23,775,556/97,384,675,328 vs W113 23,775,534/97,384,585,216
   (k/bytes/sha/spool exact; recorded, not a failure).
6. **One-day wall:** measured 6,144 s ≤ 6,606 s (**0.9301×, 462 s under**) in
   this single shared-host run; 0.7917× W113. Claim is limited to this measured
   ordinary-default 100 GB gate and its exact artifacts; no controlled
   speedup, Pile, serving, scale or 100 GB token claim.
7. **Residual evidence gaps/risks:** (a) PSS peak not sampled (sampler startup
   ordering; RSS recorded, PSS not claimed); (b) shared-host load was high and
   variable (88→361 peak), so timing deltas — especially the 462 s one-day
   margin — are observational and could vary on rerun; (c) W114 stop-hist and
   W115 marker both allocate exactly at their approved caps (zero headroom);
   (d) no W92-style canonical chunk verify/selfcheck rerun (same method as
   W113: rc=0 + external pin/size/cmp + byte-identical plan/ranges/trailer/
   columns + all 512 chi SHA-256 + 372 deterministic fields).
8. **Scope:** no token/XSTK2/A10/A10-plan edits or claims, no 100 GB token
   build, no Pile/serving/scale work, no hidden flags/private env/alternate
   product path, no guard evasion, no credit increase, no relaxation, no
   push/merge, no PID kill, no accepted artifact modified or deleted.

## 10. Verification, reproduce and artifacts

Run from the receipt root (`gates/receipts/pfp-scale/one-day-combined-100g-w118`):

```
bash scripts/verify_w118_outputs.sh
python3 scripts/collect_evidence_w118.py
python3 scripts/build_metrics_w118.py
python3 scripts/compare_w118.py
python3 scripts/verify_w118.py --arm /mnt/nvme1n1/erikg/w118/100g-default --receipt . \
  > logs/verification.txt
python3 scripts/build_checks_w118.py
python3 scripts/verify_w118.py --arm /mnt/nvme1n1/erikg/w118/100g-default --receipt .
```

`logs/verification.txt` contains the `W118_DEFAULT_FULL_100G_GATE_PASS` line
with `identity=git98e291a1+dirtyfalse+bundle4eff945b+binc09b69e8`,
`pin=312958d1f52a4793`, `size=69146841904`, `rc=0 cmp_rc=0`, geometry/gates,
`w110=run_position_reads57488/Q8`,
`w111=refine_decode_passes2341/tasks2695123`, `w112=lift_ranges32/waves1`,
`w114_stop_hist=3158016B`,
`w117_tag_peak=938793878B/fallback_parents47/tag_parents2268`,
`w115_marker_peak=707355168B/cap707355168B`,
`rss_peak_kib=454034976/rss_sampled_peak_kib=454210212/pss_samples0`,
`wall_full_s=6144`, `prep_s=1129.233`, `range_fragment_s=5014.767`,
`wires_run_s=3307.664`, `vs_w92=0.7187x`, `vs_w109=0.7838x`,
`vs_one_day=0.9301x`, `gap_vs_one_day_s=-462`, `one_day_claimed=1`,
`vs_w113=0.7917x`, `load_peak=361.65`.

Receipt artifacts: `README.md`;
`metrics/{metrics,checks,compare-w113}.json`; `identity/` (clean build
command/log/time/rc, `version.json`, binary/bundle/MANIFEST hashes, bundle
verification, guard, host/bound-inputs before/after, pre-build time);
`logs/` (run command, GNU time, 103-sample `samples.tsv`, header-only
`pss-samples.tsv` + note, sampler/waiter/PIDs, stage logs, derived
columns/contexts/chunks/carries/fragments/direct-m1/journal checks, features/
source markers, `verify/` hashes + `cmp` + chi parity + plan/ranges/trailer
comparison); `scripts/` (`command.sh`, `sampler.py`, `pss_sampler.py`,
`waiter.sh`, `verify_w118_outputs.sh`, `collect_evidence_w118.py`,
`build_metrics_w118.py`, `compare_w118.py`, `build_checks_w118.py`,
`verify_w118.py`, `verify_bundle.py`).
