# W88: fresh ordinary-default full 10 GB exact gate on merged main `f02623c3`

Base: `main` `f02623c3043590e3d18eff7c49ca30b0499192ab` ("docs: dispatch W87-W90
programming lanes"), which carries the W82 stack (`7fa044c8`/`6a90ef78`), the
merged W84 direct final m1 emitter-to-container streaming (`b5a700ef`/`e633e6ca`)
and the merged W86 band-local core prototype (`acafe5d6`/`34acfcfa`; lab-only,
no default product path change). Isolated worktree only; **no production edits**;
receipt commit only; no push/merge; no Emender/Tier1/Tier2/Architecture-B edits;
no accepted artifact modified or deleted; **no 100 GB run**. The build is the
**fresh clean ordinary default** (no `XSA_BUILD_*`, no `PFP_*`, no
`ONE_EXPANSION_*`) and the run is the **ordinary default `xsa build` command
shape** (no `--pfp`, no internal `--range-native-*`, no
`--expected-sha`/`--expected-size`, no private env).

## 0. Result in one paragraph

The freshly built unconditional default `xsa build` completed the full 10 GB
exact gate with **`rc=0`**, exact canonical output pin
`5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`, size
**7,780,454,408 B**, and external **`cmp_rc=0`** against the certified 10 GB
reference container. Journal is v4 / `complete` / 512 ranges / `chi-only` /
tail-v2 with 512/512 contexts `text_at_calls=0`, zero spool/temp/state/group
leftovers, one Route build, one row expansion (10,000,000,000 rows),
`ONE_EXPANSION_GRID checked=512 fallback=0 ownership=1 position_reads=0`, chunk
selfcheck 512/512, external chi SHA parity 512/512, and raw chi total
**2,676,925,006 = W17/W23 exactly**. Plan `a25d7b66…` (47,106 B) is
**byte-identical to W65/W79/W80/W85 10 GB plan**; trailer `7039b9f5…`
(368,694,320 B) is **byte-identical to W17/W23**; all five compact columns are
**byte-identical to W75/W79/W85 `cols10g_pf10g`**. GNU wall was **24:26.75
(1,466.75 s; epoch 1,467 s)**, CPU 113,509.51 s / **77.38 avg cores**, max RSS
**229,427,360 KiB (~218.8 GiB)**, sampled PSS peak 229,647,845 KiB, work disk
**11,717,612,874 B**, output 7,780,454,408 B, scratch total 37,034,501,438 B.
**W84 direct m1 streaming is NOT active at this ordinary default 10 GB shape**
(blocker): groups 512 / workers 256 / lanes 256 gives `slot_cap=22,104,849` and
splits the 512 ranges into **395 retained** (load ≤ 22,054,761) and **117
oversize** (load 22,139,820..33,127,198). `PFP_WIRES_RUN_FALLBACK
reason=nonoversize` skips the W62 job pipeline (`stream=0`, no
`RANGE_FRAG_JOB_PIPELINE`/`RANGE_FRAG_OVERLAP`), and the retained fallback sets
`direct=nullptr` when `oversize_ids` is nonempty. There is **no
`RANGE_FRAG_M1_DIRECT` line, no `state/m1-direct.*`, and all 512 fragment v3
headers carry staged m1 blocks (`block_count` sum 3,393,953; fragment bytes
6,242,198,029)**. Actual direct-m1 disk removal is **0 B**; exact m1 staging in
these fragments is 3,378,761,469 B, which direct streaming would replace with a
54,295,072 B directory stage + 96 B checkpoint (**net 3,324,466,301 B** if the
path were active). The exact canonical 10 GB gate passes; the requested W84
direct-m1 validation does **not** and is reported as the exact blocker below.
No 100 GB run was launched.

## 1. Fresh clean default build and identity

Clean worktree at `f02623c3043590e3d18eff7c49ca30b0499192ab`
(`git status --porcelain` empty before build; receipt files added only after
identity capture), isolated target `/tmp/w88-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w88-target-default \
  /usr/bin/time -v -o identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **5:46.35**
(user 421.59 s, sys 29.96 s, max RSS 3,868,724 KiB,
`identity/build-default.time.txt`, exit 0). Bundle:
`/tmp/w88-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-s2t8riqb/bundle`
(`identity/bundle-path.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=f02623c3043590e3d18eff7c49ca30b0499192ab dirty=false source_sha256=751655305c7acf975223f0b2301b31266b55ed37d10b0803464b12d3c8fb3244 bundle=01403902a2f2ed3d335b316aeac7ff74580d8afd0825a0ac8c4f3563f04a5be7` |
| binary SHA-256 | `3eb1d06def5a37e2b8e1c0904827db26533059d06c75c27351e8775b6f07aebe` |
| bundle SHA-256 (of MANIFEST) | `01403902a2f2ed3d335b316aeac7ff74580d8afd0825a0ac8c4f3563f04a5be7` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| chi tools | `chi_witness_chunks_test` `70fcb13e…`; `chi_chunks_selfcheck` `74b75ed9…` (byte-identical to W82/W76) |
| chi selftest | `CHI_CHUNKS_SELFTEST_PASS roundtrips=770 determinism=136 queries=2400 refusals=24 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025 cursor_merges=7060 append_merges=6 append_determinism=4 fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4 synthetic512_windows=64` |
| W86 presence | W86 is lab-only receipt content; no default product path or output change (exact `cmp_rc=0`) |

Every build and run used `env -i` with no `XSA_BUILD_*`, no `PFP_*` and no
`ONE_EXPANSION_*` env.

## 2. Ordinary default full 10 GB command and monitoring

Exact wrapper (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w88/10g-default`:

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w88-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pf-10gb.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w88/10g-default/scratch \
  -o /mnt/nvme1n1/erikg/w88/10g-default/out/index
```

- No `--pfp`, no `--range-native-*`, no `--expected-sha`/`--expected-size`, no
  private env (asserted by `scripts/verify_w88.py` against `logs/command.sh`).
- `taskset -c 0-255` documented (same as W82/W76/W65); the default geometry
  selects `workers=256, lanes=256, groups=512`. `slot_cap` is grant/geometry
  determined (~22.10M; team width only changes the shared-lane rounding), so
  the mixed retained/oversize split persists for any affinity (max load 33.13M
  > 22.10M; a smaller team slightly lowers `slot_cap`).
- Inputs (validated from W17/W65/W82 receipts): raw
  `/mnt/nvme2n1/erikg/pf-10gb.txt` **10,000,000,000 B** SHA-256
  `178f411b196e6741c473b4bbf442086bc64e8c4ae102359fc3c0e3f17a12085d`; map
  `/mnt/nvme2n1/erikg/pilemap100` (`seps.bin` 66,494,092 B, SHA-256
  `daab7cf7ab5772b3ef56ca32fe6428a8df5759ec962069aefb8325cda283f4d4`);
  read-only canonical reference
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/onemode-gates-131037/g10/i.sxi2`
  (7,780,454,408 B; not modified).
- Detached under `setsid nohup` with 60 s process/load/free sampler, 30 s
  `smaps_rollup` PSS sampler for `range_fragment`, and waiter; 25 arm samples
  and 29 PSS samples captured (`logs/samples.tsv`, `logs/pss-samples.tsv`).
- Shared host was contended (recorded): W85 and W89 builds and a W90 10 GB
  vocab-bucket bench were active concurrently (`logs/processes-before-arm.txt`,
  `logs/samples.tsv`). Load before arm `32.93 65.00 73.22`; sampled load1 peak
  **290.12**; last 20.48. Wall/CPU/phase timings are shared-host observations.
- Start `2026-12-20T12:15:59Z` (epoch 1797768959) -> end
  `2026-12-20T12:40:26Z` (epoch 1797770426); waiter done `12:40:32Z`.

## 3. Exact result

- `rc=0`, GNU time `Exit status: 0`; **wall 24:26.75** (GNU 1,466.75 s; epoch
  delta **1,467 s**), user 110,037.10 s + sys 3,472.41 s = **113,509.51
  CPU-s (77.38 avg cores)**, max RSS **229,427,360 KiB (~218.8 GiB)**, sampled
  PSS peak **229,647,845 KiB** (anon 207,816,588; file 25,074,014; threads
  1,276; children 506), major/minor faults 6,369,713 / 317,130,351; FS
  inputs/outputs 50,895,976 / 276,073,896 blocks.
- External `sha256sum`: `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`
  (`logs/verify/index.sha256`); exact size 7,780,454,408 B
  (`logs/verify/index-size.txt`).
- **External `cmp_rc=0`** against the certified reference
  (`logs/verify/cmp-rc.txt`, empty `cmp.txt`, 3.20 s); reference SHA-256 is the
  same pin (`logs/verify/reference.sha256`).
- Plan `a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd`
  (47,106 B), **byte-identical to W65/W79/W80/W85 10 GB plan**; ranges
  `795a3681…` (54,767 B); trailer `7039b9f5…` (368,694,320 B) **byte-identical
  to W17/W23**. All five compact columns (`parse.u64`, `typemeta`, `inverse`,
  `histogram`, `vocab`) are **byte-identical to W75 `cols10g_pf10g`**
  (`logs/verify/columns-parity.txt`).
- Container members (10, full hash list in `logs/verify/member-hashes.txt`):
  m1 id1 **3,254,868,712 B** `9c03462e…`; m4 id4 12 B; m5 id5 **1,294,231,276 B**
  `0afb4a42…`; m7 id7 256 B; m10 id10 0 B; m11 id11 **434,360,504 B**
  `5c86418d…`; m12 id12 **27,571,784 B** `53e79182…`; m13 id13
  **2,400,727,096 B** `1d9722d9…`; m15 id15 3,604,040 B; m20 id20
  **365,090,256 B** `fe113b91…`.
- Compressed chi: 512/512 ranges, raw = unique **2,676,925,006** (identical to
  W17/W23 raw total), **41,111 chunks**, chunk bytes **4,181,029,145**
  (raw u64 bytes 21,415,400,048; saved 17,234,370,903). Chunk selfcheck
  **512/512 PASS** (`CHUNK_SELFCHECK_PASS ranges=512 raw=2676925006
  unique=2676925006 chunks=41111 bytes=4181029145`, rc 0); external chi file
  SHA equals every `groups.ndjson` record (`files=512 unique=512 mismatches=0
  bad=[]`).

## 4. Geometry, path and contract evidence

- **Default geometry / capacity**: `RANGE_NATIVE_PLAN_CAPACITY workers=256
  descriptors=9129290112 grant=1073741824 slots=22105725
  requested_target=100000000 capacity_target=16579293 target=16579293
  action=clamp`; `RANGE_FRAG_PLAN n=10000000001 m=318164488 jobs=993
  ranges=512 requested=512 target=100000000`; final `slot_cap=22104849`,
  `total_slot_capacity=5658841344`, `posting_extent=14097974032`,
  `posting_ram=0`, `budget_bytes=1073741819`.
- **View / prep**: `PFP_VIEW_PHASES census_s=0.285597 scatter_s=10.294506
  plcp_s=12.744145 rmq_s=0.338427 total_s=23.663644`;
  `PFP_VIEW_SCRATCH scratch_bytes=7437094933 stride_bytes=0
  input_parse_bytes=1272658016`. `PFP_PARSE` occurrences 318,164,488, words
  234,472,723, owned_offsets 9,129,290,112, workers 32, `root_workers=8`,
  phase sum 16.824 s (scan 5.977 / root 3.136 / radix 1.402 / gather 3.910 /
  name 2.400); `PFP_ID_PARSE` symbols 318,164,488, occurrences 10,261,682,
  root_workers 8, phase sum 0.770 s. **W71 lift is not selected at 10 GB**
  (census chooses direct leaf rank; `PFP_STAGE leaf.1`/`rank`, no `PFP_LIFT*`
  lines). **W75 vocab** bucket writer: k=234,472,723, bytes 12,880,853,680,
  groups=1, `payload_spool=0`, block 1,048,576, workers 32,
  `XSA_SHAPE site=vocab choice=buckets reason=forced_buckets`.
- **Route**: exactly one `RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=81.169344
  cpu_s=10137.383918 maxrss_kib=35074208`; `RANGE_FRAG_ROUTE_PHASES view_s=
  24.694212 route_s=56.415677 root_census_s=1.264751 root_plan_s=0.270696
  root_encode_s=12.326517 refine_s=41.605032 refine_decode_s=19.678336
  refine_encode_s=20.700817 refine_space_s=0.199564 refine_parents=173
  refine_steps=900 refine_splits=173 refine_unary=0 refine_keep=0
  root_buckets=31355 final_bands=993 max_depth=87 refined_offsets=7081818604
  root_offsets=9129290112 posting_extent=14097974032 posting_ram=0
  workers=256 grant=1073741824`. **W79 mapped encode**:
  `root_encode_lanes=256 root_encode_enc_type=512 root_encode_map=1
  refine_encode_map_batches=23 refine_encode_stage_batches=23
  refine_encode_stage_out_peak=0 refine_encode_map_out_peak=765663824
  refine_encode_direct=0`; **W65 chunked decode**:
  `refine_decode_chunk_passes=196 refine_decode_chunk_tasks=225236
  refine_encode_threads_min=256 refine_waves_singletons=0`.
- **Paged directory / shared plan**: publish bands 993, pages 16, digest
  `8c1cb758466b2738`; final `plan_builds=1 plan_adopts=629 plan_jobs=993
  plan_resident_bytes=0 plan_from_bands=1`; `RANGE_NATIVE_SHARED_PLAN
  publishes=1 resident_bytes=0 scans=0 exact=0`.
- **Wires+Run mixed retained/oversize path** (see §5 blocker):
  `PFP_WIRES_RUN_FALLBACK reason=nonoversize ranges=512 lanes=256`;
  `PFP_WIRES_RUN_POLICY schedule=lpt lanes=256 ranges=512 ready_credit=256
  stream=0`; `RANGE_FRAG_WIRES_PHASES lane_prepare 0.100809 / oversize_scan
  157.441444 / retained_scan 250.037943 / compose 0.090552 / replay 178.977051
  / save 0.759036 / wires 591.441557`; `RANGE_FRAG_WIRES ranges=512
  runs=3474883891 fresh=440 open=71 order_calls=993 order_desc=9129290112
  expand_rows=0`; `RANGE_FRAG_RETAIN ranges=512 lanes=256 batches=3
  oversize_batches=1 slot_cap=22104849 retained_ranges=395
  nonretained_ranges=117 replayed=395 replay_rows=6562509966
  replay_order_calls=0`; `RANGE_FRAG_RUN ranges=117 lanes=117
  rows=3437490034 expand_rows=3437490034 order_calls=363
  order_desc=3144184996 wall_s=172.234644`;
  `RANGE_FRAG_SESSION_PHASES plan_s=33.141901 wires_s=609.364369
  run_s=379.725532 session_wall_s=1104.771094`. One Route build; one row
  expansion: retained ranges emitted in Wires (6,562,509,966 rows) + oversize
  ranges expanded in Run (3,437,490,034 rows) = **10,000,000,000 rows**.
  `ONE_EXPANSION_GRID enabled=1 ranges=512 checked=512 fallback=0
  primary_wires=512 rows=10000000001 closed_runs=3474883891
  m11_samples_seed=54295061 local_runs=3474883962 ownership=1
  position_reads=0 cache_verify_mismatches=0 after_head=9129290112`;
  `ONE_EXPANSION_GRID_CERT ops=275219929 after_head=234472723
  bytes=636328980 cpu_s=338.748567`; `PFP_WIRES_RUN_CERT parallel=1
  threads=256 wall_s=2.211092`.
- **W70 fragment v3 / m13 24 B**: 512/512 `XSBFRG01` version 3; fragment bytes
  **6,242,198,029**; `block_count=3,393,953`, `m11_count=54,295,061`,
  `m12_count=3,393,442`, `m13_count=99,899,961`, m13 staging directory
  3,145,728 B. Assembly `BOUNDARY_CONCAT_PROFILE blocks=3393442
  m1_direct_blocks=3392930 m1_seam_blocks=512` (these are W70 assembly
  block-classification counters on staged m1 blocks, **not** W84 emitter
  streaming); `BOUNDARY_ASSEMBLE_PROFILE payload_bytes=3200571304
  directory_bytes=54295072 blocks=3393442 m11=54295061 m12=3393442
  m13=99899961 chi_raw=2676925006 chi_distinct=2676925006 chi_overlaps=0
  chi_runs=512`; `SXI2_PASS bytes=7780454408 lite=1 members=10`.
- **W72 compact carry ledger**: 512 `carries/carry.<g>` only, 8,336 B each =
  4,268,032 B; no `carries/full.*`, no `chi-carry`, no `writer-carry`;
  `groups.ndjson` 512 records with only `basis_plan_sha256`,
  `basis_wires_sha256`, `chi`, `fragment`, `tail`, `writer_mode`;
  `REPAIR_LEDGER where=wires mode=compact policy=compact-chi-only
  prefix_cap=4294967296 ranges=512 repairs=81668 max_local=213
  max_prefix=81668 prefix_sum=21251234 ledger_bytes=2625664
  local_slice_bytes=2613376 naive_prefix_bytes=680039488
  digest=e232d9562ec009f1`.
- **W73 bounded tail-v2 fold**: `RANGE_FOLD_TRANSPORT tails=512 source=list
  argv_tail_paths=0 argv_bytes=326 credit_bytes=658168538112`;
  `BALANCED_FOLD shards=512 merges=511 rows=10000000001 acc_bytes=693236576
  acc_sha256=d5f50a529b202ea8cc4019722e2c865988abb0757c1e251c9350a21c3bf39169
  workers_cap=16 workers_used=16 resident_peak_bytes=3033413048
  spill_files=0 spill_bytes=0`; `RANGE_FOLD tails=512 bytes=368694320
  contract=xsa-range-tail-v2 spill_files=0`.
- **W74 bounded chi-union**: `XSA_CHI_CHUNK_MERGE fragments=512 chunks=41111
  ranges=64 windows=32768 max_active=512 max_block_bytes=7680
  cursor_buffer_credit_bytes=503316480 budget_bytes=1006632960 reader_files=512
  reader_fds=64 fd_cache_max=64 fd_cache_opens=460336 fd_cache_evictions=460272
  fd_cache_hits=422398 fanin_limit=64 max_tree_fanin=64 max_tree_depth=2`;
  `XSA_CHI_UNION_EXTERNAL reason=auto_raw_exceeds_grant fragments=512 runs=512
  ranges=64 raw=2676925006 distinct=2676925006 duplicates=0
  chunk_values=7864320 generation_workers=1 generation_s=10.575815
  count_s=6.528285 encode_s=11.642788 peak_rss_kb=560716`;
  `BOUNDARY_FULL_M5 fragments=512 raw=2676925006 chi=2676925006 overlaps=0
  bytes=1294231276 union=external_sorted`.
- **Contexts / journal / leftovers**: 512/512 `full/range.<g>/context.stderr`
  have one `SIDEBAND_TIME` and `text_at_calls=0`; `journal.format=
  xsa-range-fragment-v4`, `state=complete`, `ranges=512`,
  `writer_mode=chi-only`, `tail_contract=xsa-range-tail-v2`,
  `groups.count=512`; `groups.ndjson` 512 records g=0..511 all chi-only,
  no group/chi_carry key; zero files matching `rows.*`, `sideband.*`,
  `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`, `*.tmp`, `*.temp`,
  `*.tmp-range-fragment`, `.route-dir-*`, `fold.spill.*`; `state/` empty; all
  range scratch dirs empty; no group artifact; no scratch-root tmp.
  512/512 `ONE_EXPANSION_WRITER` (`state_ok=1 carry_ok=1`) and 512/512
  `ONE_EXPANSION_CHUNK_MERGE`; writer totals `events=3474883891
  ordinary=2676869383 deferred=55621 finish=2 total=2676925006`.

## 5. W84 direct-m1 blocker (exact)

At the **ordinary default 10 GB geometry** the 512 ranges split across the
lane slot capacity:

- `slot_cap=22,104,849`; per-range load min 2,421,771, max 33,127,198, sum
  9,129,290,112; **395 retained** ranges have load ≤ 22,054,761; **117
  oversize** ranges have load 22,139,820..33,127,198 (> slot_cap).
- Therefore `all_oversize=false`: `PFP_WIRES_RUN_FALLBACK reason=nonoversize
  ranges=512 lanes=256` skips the W62 job pipeline, and
  `PFP_WIRES_RUN_POLICY … stream=0`; no `RANGE_FRAG_JOB_PIPELINE` /
  `RANGE_FRAG_OVERLAP` lines and no W81 tile counters.
- In the retained/oversize fallback (`range_fragment.cpp` around the
  `DirectM1Stream* dm = oversize_ids.empty() ? start_direct() : nullptr;`
  branch), 117 oversize ranges make `dm` null. W84's documented supported scope
  explicitly excludes "retained path with any oversize range (run-stage
  replay)".
- Result: **no `RANGE_FRAG_M1_DIRECT` / `RANGE_FRAG_M1_ADOPT` line; `state/`
  is empty (no `m1-direct.dir`/`.ckpt`); every fragment v3 has
  `block_count > 0` (sum 3,393,953; fragment bytes 6,242,198,029); assembly
  runs the m1 ingest/encode path (`ingest_block_s=42.896032
  encode_sum_s=62.313399`, `BOUNDARY_ASSEMBLE_PROFILE payload_bytes=
  3,200,571,304 directory_bytes=54,295,072 blocks=3,393,442`)**.
- Direct-m1 disk accounting at this exact 10 GB shape: m1 fragment staging
  `3,378,761,469 B` = fragment payload minus m11/m12/m13 (formula validated
  against W84 100 MB base `37,343,813 B` and 1 GB base `356,272,985 B`);
  would-be directory stage `16 × 3,393,442 = 54,295,072 B` + 96 B checkpoint;
  **net removal if active = 3,324,466,301 B; actual removed = 0 B**.
  W84's 100 GB projection is 30,366,571,989 B (proportional 10 GB share
  3,036,657,199 B); the exact 10 GB block geometry is 3,324,466,301 B.
- Consequence: **W88 verifies the exact canonical 10 GB gate, but cannot claim
  W84 direct-m1 streaming active (fragment `block_count==0`, direct/seam blocks,
  directory stage, reorder window)**. Fixing this requires a W84 extension for
  the mixed retained/oversize default shape (or an explicitly authorized
  alternate-geometry arm, which this ordinary-default gate does not run).

## 6. Phase timings and comparisons

All timings from `logs/arm-time.txt`, `logs/stages.stderr`,
`logs/assemble.stderr`, `logs/fold.stderr` and file mtimes
(`metrics/metrics.json`).

| phase | W88 10 GB default | W82 100 GB default | W88/W82 | W88 vs W82 per-10 GB share |
|---|---:|---:|---:|---:|
| GNU wall / epoch | **1,466.75 s / 1,467 s** | 11,101 s / 11,102 s | **0.1321x** | 1.3214x (1,110.2 s share) |
| CPU total / avg cores | 113,509.51 s / **77.38** | 895,102.86 s / 80.63 | 0.1268x / 0.9597x | — |
| max RSS KiB / PSS peak KiB | 229,427,360 / 229,647,845 | 461,605,840 / 461,699,246 | 0.4970x | — |
| prep (parse/vocab/columns) | **186.783 s** | 1,952.862 s | 0.0956x | 0.9565x |
| — parse columns | 27.559 s | 483.576 s | 0.0570x | — |
| — id/lift/inverse | 16.184 s (no lift; direct leaf) | 650.510 s (W71 lift) | 0.0249x | — |
| — vocab (`payload_spool=0`) | 116.650 s | 629.758 s | 0.1852x | — |
| — post-vocab finalize | 26.391 s | 189.019 s | 0.1396x | — |
| range-fragment portion | **1,280.217 s** | 9,149.138 s | 0.1399x | 1.3993x |
| helper run-native | **1,109.805 s** | 7,969.866 s | 0.1393x | — |
| — View total (census/scatter/plcp/rmq) | 23.664 s (0.286 / 10.295 / 12.744 / 0.338) | 149.162 s (0.731 / 55.751 / 90.813 / 1.866) | 0.1586x | — |
| — Route build (builds=1) | **81.169 s** | 2,018.840 s | 0.0402x | 0.4021x |
| — plan phase | 33.140 s | 57.992 s | 0.5715x | — |
| — Wires+Run (session wires+run) | **989.090 s** (wires 609.364, run 379.726) | 5,821.050 s | 0.1699x | 1.6992x |
| — session wall | 1,104.771 s | 7,906.894 s | 0.1397x | — |
| post-helper tail | **170.411 s** | 1,179.272 s | 0.1445x | — |
| — fold | 50.382 s | 289.574 s | 0.1740x | — |
| — assemble | **98.034 s** (profile 98.025) | 722.937 s | 0.1356x | — |
| — hash | 6.055 s | 47.904 s | 0.1264x | — |
| — group journal / finish | 5.816 s / 5.247 s | 47.743 s / 47.506 s | — | — |
| work disk (`work_total`) | **11,717,612,874 B** | 101,008,097,026 B | 0.1160x | 1.1601x |
| scratch total | 37,034,501,438 B | 332,136,216,421 B | 0.1115x | — |
| output | 7,780,454,408 B | 69,146,841,904 B | 0.1125x | — |
| load1 sampled peak | 290.12 (before 32.93, last 20.48) | 273.42 | — | — |

Other comparisons: vs W76 100 GB wall 0.1151x; vs W17 10 GB default 2,367.35 s
**0.6197x**; vs W23 10 GB combined 2,610.27 s **0.5620x**; vs 6,606 s one-day
budget **0.2221x** (10 GB, not the 100 GB budget target). `work_total`
component breakdown: full 4,875,913,093; fragments 6,242,198,029; wires
224,861,392; carries 4,268,032; trailer 368,694,320; logs 788,562; state 0;
columns 17,536,426,331; scratch 37,034,501,438; retained work+output
19,498,067,282 B. W84 100 GB projected net m1 removal 30,366,571,989 B
(per-10 GB share 3,036,657,199 B) vs W88 exact 10 GB shape 3,324,466,301 B if
active; W88 actual removed 0 B (blocker §5).

## 7. Fragmentation / artifact parity and W84 deltas

| artifact | W88 10 GB | parity / baseline |
|---|---|---|
| container | `5f133df3…` / 7,780,454,408 B | external `cmp_rc=0` vs reference; same pin as W17/W23/W22 |
| plan | `a25d7b66…` / 47,106 B | byte-identical W65/W79/W80/W85 10 GB plan (993 jobs, 512 ranges, target 100,000,000) |
| ranges.txt | `795a3681…` / 54,767 B | new 512-range 10 GB partition; 512 ranges, rows sum 10,000,000,000, load sum 9,129,290,112 |
| trailer | `7039b9f5…` / 368,694,320 B | byte-identical W17/W23 10 GB baseline |
| columns | parse `99a67029…`, typemeta `17781cbf…`, inverse `861d6002…`, histogram `49a0c7ed…`, vocab `1d372751…` | all five byte-identical W75 `cols10g_pf10g` |
| raw chi total | 2,676,925,006 | identical W17/W23 10 GB total; unique 2,676,925,006 |
| chi chunks | 41,111 / 4,181,029,145 B | selfcheck 512/512; external SHA 512/512 vs groups.ndjson |
| fragment v3 | 512/512, 6,242,198,029 B, blocks 3,393,953 | m13 24 B + 6,144 B dir; W84 direct m1 not active (block_count > 0). W82/W76 100 GB fragments are 55,738,673,421 B (1/10 linear 5,573,867,342 B); W88 is 1.120x linear (512 headers, m13 dir/count, m1 staging 3,378,761,469 B; direct m1 would leave 2,863,436,560 B fragments before 54,295,168 B dir/ckpt). W84 1 GB base/final fragments are 674,196,033 / 317,923,048 B. |
| carries | 512 × 8,336 = 4,268,032 B | compact-only; no full/chi/writer carry |
| assembly m1 terms | payload 3,200,571,304; directory 54,295,072; blocks 3,393,442; m11 54,295,061; m12 3,393,442; m13 99,899,961 | matches W17/W23 payload/directory/raw chi totals |

## 8. Verification, reproduce and artifacts

Run from the receipt root (or pass `--receipt .`):

```
python3 scripts/build_metrics.py
python3 scripts/collect_evidence.py
python3 scripts/verify_w88.py --arm /mnt/nvme1n1/erikg/w88/10g-default --receipt .
python3 scripts/verify_bundle.py \
  --root /tmp/w88-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-s2t8riqb/bundle \
  --expected 01403902a2f2ed3d335b316aeac7ff74580d8afd0825a0ac8c4f3563f04a5be7 --name default
```

`logs/verification.txt`:
`W88_DEFAULT_FULL10G_EXACT_GATE_PASS_WITH_W84_DIRECT_M1_BLOCKER
identity=gitf02623c3+dirtyfalse+bundle01403902+bin3eb1d06d
command=ordinary_default_no_private_env_flags pin=5f133df37dd24cea
size=7780454408 rc=0 cmp_rc=0 geometry=groups512/workers256/lanes256
slots22104849 target16579293 plan=a25d7b66/993jobs/512ranges route_builds=1
route_wall_s=81.169 w65_chunked_decode=196passes/225236tasks
w70_fragment=v3_512/512_m13_24B/m1_staged_blocks3393953
w72_carry=compact512/4268032B/no_duplicates
w73_fold=credit658168538112/workers16/spill0/list_transport
w74_fanin=fd_cache64/opens460336/evictions460272/hits422398/block7680/credit503316480/depth2
w75_vocab=payload_spool0/buckets/k234472723
w79_route=root_map1/rung512/lanes256/refine_map23/stage_out0
w80_view=census0.286s/root_workers8
wires_run=mixed_retained395/oversize117/job_pipeline=0/run_expand3437490034
w84_direct_m1=INACTIVE_BLOCKER(no_M1_DIRECT/frag_block_count>0/state_empty)
row_expansions=1/rows10000000000 chunks=41111/4181029145 raw=2676925006
contexts=512/512_text_at_calls0 journal=v4/chi-only/tail-v2/512_groups
chunk_selfcheck=512/512 matched_verify=0/0(no_same_plan_raw_baseline)
plan_byte_identical_w65_w85=1 trailer_byte_identical_w17_w23=1
columns_byte_identical_w75=1 wall_full_s=1467 prep_s=186.783
range_fragment_s=1280.217 wires_run_s=989.090 vs_w82_100g=0.1321x
vs_w82_per10g=1.3214x vs_w17_10g=0.6197x vs_one_day=0.2221x
maxrss_kib=229427360 pss_peak_kib=229647845 work_disk=11717612874
direct_m1_removed=0 direct_m1_would_remove=3324466301 load_peak=290.12`.

- Identity: `identity/` (build log/time/cmd, version.json/txt, xsa.sha256,
  MANIFEST-build.sha256, bundle-path/verify, guard, chi tools/selftest,
  git-head, git-status-before, load/nproc/lscpu/free/df snapshots).
- Run/monitor logs: `logs/` (`command.sh`, arm-time/stdout/stderr/rc,
  start/end UTC+epoch, PIDs, sampler/pss/waiter scripts and TSV samples,
  waiter.log, load/mem/free/process snapshots, `stages.stderr`,
  `assemble.stderr`, `fold.stderr`, `journal.json`, `groups.ndjson`,
  `range-plan.txt`, `ranges.txt`, `errors.log`, `checkpoint.journal`,
  `columns.txt`, `fragment-v3.txt`, `carries.txt`, `contexts.txt`, `chunks.txt`,
  `journal-checks.txt`, `disk-usage.txt`, `features-w88.txt`,
  `default-fast-stack-guard.log`, `verification.txt`).
- Verification artifacts: `logs/verify/` (`index.sha256`, `index-size.txt`,
  `reference.sha256`, `cmp-rc.txt`, `cmp.txt`, `sha-time.txt`, `cmp-time.txt`,
  `chunk-selfcheck.txt/.time.txt/.rc`, `chi-file-sha256.txt`,
  `chi-file-sha256-check.txt`, `matched-ranges.txt`,
  `matched-ranges-notes.txt`, `plan-trailer-parity.txt`, `columns-parity.txt`,
  `member-hashes.txt`, `chi_witness_chunks_test`, `chi_chunks_selfcheck`).
- Scripts: `scripts/` (`verify_w88.py`, `build_metrics.py`,
  `collect_evidence.py`, `verify_bundle.py`, `chi_chunks_selfcheck.cpp`,
  `chi_witness_chunks_test`, `chi_chunks_selfcheck`, sha files).
- Metrics: `metrics/metrics.json`.
- Scratch preserved for inspection: `/mnt/nvme1n1/erikg/w88/10g-default`
  (scratch 37,034,501,438 B, output 7,780,454,408 B).

## 9. Gaps, blockers and residual risks

1. **W84 direct m1 blocker (primary)**: ordinary default 10 GB shape (512
   groups, slot_cap 22,104,849) is mixed 395 retained / 117 oversize;
   `reason=nonoversize` skips W62 job pipeline and retained fallback leaves
   direct m1 null. No `RANGE_FRAG_M1_DIRECT`, no directory/ckpt, fragment
   `block_count>0`; actual direct-m1 disk removed 0 B (exact shape projection
   3,324,466,301 B). W62/W81 job-pipeline evidence is also absent for the same
   reason. The exact canonical gate still passes (`rc0`/pin/size/`cmp_rc=0`).
2. **W71 lift not exercised at 10 GB**: the census formula chooses direct leaf
   rank (`PFP_STAGE leaf.1`/`rank`; no `PFP_LIFT*` lines). W70/W72/W73/W74/W75
   evidence is present; W79 mapped encode (`root_encode_map=1`), W80 View
   census/root scatter, W65 chunked decode are present.
3. **Chunk canonical verify/convert**: plan `a25d7b66` (512 ranges, target
   100,000,000) has no prior full 10 GB raw-chi work tree; W17/W23 used plan
   `d126dae1` (64 ranges, target 50,000,000) with **0 shared row intervals**
   (`matched-ranges.txt`). All 512 ranges pass standalone chunk selfcheck,
   external chi SHA matches `groups.ndjson` 512/512, raw chi total and trailer
   match W17/W23, and global exactness is proven by `cmp_rc=0`.
4. **Shared-host contention**: W85/W89 builds and a W90 10 GB vocab bench ran
   concurrently; load peak 290.12. Wall/CPU/vocab deltas are directional; the
   exact hashes, pins, counters and contract checks are deterministic.
5. **No 100 GB run** (lane instruction); no production/default/Lean/Emender/
   Tier1/Tier2/Architecture-B/token-view edits; no push/merge.
