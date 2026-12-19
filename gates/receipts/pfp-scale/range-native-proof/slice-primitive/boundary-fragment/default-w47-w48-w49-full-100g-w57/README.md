# W57: fresh ordinary-default full 100 GB exact gate on main `0158eb7a` (W56 promotion)

Base: `main` `0158eb7a1f3d1d547115ab2e1cb2a86f50bc2665` ("merge: promote
W47/W48/W49 fast stack to unconditional default xsa build (W56)"). Isolated
worktree only; **no production edits**, receipt commit only; no push/merge; no
Emender/Tier-2/Architecture-B edits; no accepted M5/W37/W44/W45/W46/W47/W48/W49
artifact was modified or deleted. The build is the **fresh clean ordinary
default** (no `XSA_BUILD_*`, no `PFP_*`, no private compile gate env), and the
run is the **ordinary default `xsa build` command shape** with **no private
flags/env, no `--pfp`, no internal `--range-native-*` flags, and no
`--expected-sha`/`--expected-size`**.

## 0. Result in one paragraph

The freshly built **unconditional default `xsa build`** completed the full
100 GB exact gate with **`rc=0`**, exact canonical output pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, size
**69,146,841,904 B**, and external **`cmp_rc=0`** against the certified
reference container. The default geometry resolved **groups=512 / workers=256 /
lanes=256**, target clamped to `16,579,293`, slots prelim `22,105,725` -> final
`22,104,849`, and the plan SHA `d2c1b61d...` is **byte-identical to W47**; the
trailer SHA `ad23d48b...` (2,305,821,176 B) and all 512 per-range `chi` files
(SHA-256 `512/512` identical to W47) are unchanged. `PFP_WIDE_LANE_POLICY ...
default_activation=ACTIVE`, lookahead `L=128/G=3/bin=513`,
`PFP_ROUTE_PARALLEL team=256 pool=256 fallback=0`, paged
directory/construction and shared immutable plan are active with the same
adaptive frontier/page/work numbers as W47 (`frontier_reserved=6898`,
`frontier_peak=737`, `cache_pages=6`, `window_credit_bytes=7,888,896`,
`work_required_bytes=48,090,720`), one Route build (`builds=1`, wall
**2,762.964 s**), one-expansion primary grid `checked=512/fallback=0/
primary_wires=512/position_reads=0`, W48 staging active
(`refine_encode_batches=595`, `refine_encode_direct=0`), and W49 bounded
Wires|Run overlap active (`stream=1`, `default_activation=ACTIVE`,
`retained_ranges=0/nonretained_ranges=512`, `overlap_s=4,054.420`,
`emit_before_all_scans=475`), with compressed chi chunks
(369,287 chunks / 38,403,890,676 B), 512/512 contexts `text_at_calls=0`,
journal `xsa-range-fragment-v4`/`complete`/`chi-only`/`xsa-range-tail-v2` with
512 groups, no spool/temp/state/group leftovers, `CHUNK_SELFCHECK_PASS
ranges=512`, and 111/111 matched-boundary canonical chunk `verify exact=1` and
`convert BYTE_IDENTICAL`. GNU wall was **4:22:52 (15,773 s epoch;
GNU 15,772 s)**, CPU **1,589,287.89 s (1,425,658.65 user + 163,629.24 sys;
100.76 avg cores)**, GNU/helper max RSS **458,183,784 KiB (~437.0 GiB)**,
sampled PSS peak **458,146,908 KiB** (anon peak 261,094,428 KiB, file peak
213,410,818 KiB). This full wall **includes 3,957.72 s (~66 min) of ordinary
parse/vocab/columns setup** before the range-fragment helper starts (W47
skipped that setup with precomputed internal columns). The range-fragment
portion was **11,815.28 s = 0.9728x W47's 12,145.52 s range-only wall**;
full default pipeline is **2.3877x the 6,606 s one-day 100 GB-equivalent
budget**. W57 default full gate **PASS** (rc0 + exact pin + external cmp).

## 1. Fresh clean default build and identity

Clean worktree at `0158eb7a1f3d1d547115ab2e1cb2a86f50bc2665` (`git status
--porcelain` empty before build; receipt files were added only after identity
capture), isolated target `/tmp/w57-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w57-target-default \
  /usr/bin/time -v -o identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **4:23.47**
(user 411.26 s, sys 36.30 s, max RSS 3,335,200 KiB,
`identity/build-default.time.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=0158eb7a1f3d1d547115ab2e1cb2a86f50bc2665 dirty=false source_sha256=c300cecf08fe31c29bea3314ad46424632d70209cba79411164458decdb7d3b0 bundle=9103741135f08fe56ede7fc77d8992c314e434678fc96a2bee3615dd44580098` |
| binary SHA-256 | `8665ff57bb37979ca7cbfb29bef74954b87206674275f035afb313b0e6707378` |
| bundle SHA-256 (of MANIFEST) | `9103741135f08fe56ede7fc77d8992c314e434678fc96a2bee3615dd44580098` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| chi tools | `chi_witness_chunks_test` SHA-256 `2431fc88...` (same as W47); `chi_chunks_selfcheck` SHA-256 `ef80c7a1...` (same as W47); selftest `CHI_CHUNKS_SELFTEST_PASS roundtrips=108 determinism=136 queries=2400 refusals=22 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025 cursor_merges=7060 append_merges=6 append_determinism=4` (`identity/chi-unit-selftest.stdout.log`) |

Every build and run below used an `env -i` environment with no
`XSA_BUILD_*`, no `PFP_*` runtime gate env and no `ONE_EXPANSION_*` env.

## 2. Ordinary default full 100 GB command

Exact wrapper command (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w57/100g-default`, `taskset -c 0-255`, GNU `/usr/bin/time
-v`, detached under `setsid nohup` with wrapper/time/xsa/helper PID files, 60 s
process/load/free sampler, 30 s `smaps_rollup` PSS sampler, and waiter:

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o logs/arm-time.txt \
  /tmp/w57-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w57/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w57/100g-default/out/index
```

Notes:
- **No** `--pfp`, no `--range-native-*`, no `--expected-sha`/`--expected-size`,
  no `-v` and no private env. `logs/command.sh` is asserted by
  `scripts/verify_w57.py` to contain none of `XSA_BUILD_`, `PFP_`,
  `ONE_EXPANSION_`, `--pfp`, `--range-native`, `--expected-sha`,
  `--expected-size`.
- Because the ordinary default command is quiet (no `-v`), the driver passes
  `--range-native-quiet` internally; `RANGE_FRAG_COORDINATOR` /
  `RANGE_FRAG_DONE` / `RANGE_FRAG_RANGE_RECORDED` lines are intentionally
  suppressed on driver stderr. Completion is proven by `rc=0`, exact output
  pin/size, `journal.json` (`state=complete`), stage logs in scratch, and
  external `cmp_rc=0`; `logs/arm-stderr.log` contains only the driver's
  `VOCAB_WRITER` note. Phase timings below come from the stage logs, file
  timestamps and GNU time.

Inputs (verified identity in `logs/journal.json`):
- raw `/mnt/nvme2n1/erikg/pile-head100.txt`: 100,000,000,000 B, SHA-256
  `de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd`.
- map `/mnt/nvme2n1/erikg/pilemap100/seps.bin`: 66,494,092 B, SHA-256
  `daab7cf7ab5772b3ef56ca32fe6428a8df5759ec962069aefb8325cda283f4d4`.
- columns computed by the ordinary build inside scratch (no
  `--range-native-internal`): parse.u64 25,450,675,904 B (`d122a5db...`),
  inverse 25,450,675,904 B (`796e3cb2...`), phrases.ref 49,501,774,200 B
  (`eb302b35...`), vocab 117,967,420,633 B (`64bfd881...`), histogram 2,048 B
  (`d8bd9ad3...`). Sizes match the W47 precomputed columns; parse/phrases/
  inverse/vocab hashes match W47's m5-100g columns (`logs/journal.json`
  `identity.columns`).
- read-only canonical reference:
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  (69,146,841,904 B, SHA-256 `312958d1...`; not modified).

Host before arm: Mem available ~882.5 GB (total 1,081.96 GB), free
`/mnt/nvme1n1` 7,558,080,339,968 B, free `/mnt/nvme2n1` 5,255,808,503,808 B,
load `8.05 26.85 67.83` (shared host). Run UTC start `2026-12-19T04:54:35Z`
-> end `2026-12-19T09:17:28Z`. PIDs: wrapper 127278, `/usr/bin/time` 127283,
xsa driver 127284, helper `range_fragment` 202305 (up to 512 `xsa_finish`
children); waiter done `2026-12-19T09:17:42Z`.

### 2.1 Exact result

- `rc=0`, GNU time exit status 0; `logs/arm-time.txt`: wall **4:22:52
  (15,772 s; epoch delta 15,773 s)**, user 1,425,658.65 s + sys 163,629.24 s =
  **1,589,287.89 CPU-s (100.76 avg cores; GNU 10076%)**, max RSS
  **458,183,784 KiB (~437.0 GiB)**, minor/major faults
  3,431,219,428 / 122,702,126; FS inputs/outputs 2,311,738,904 /
  4,554,189,904 blocks.
- External `sha256sum`: `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (`logs/verify/index.sha256`); exact size 69,146,841,904 B
  (`logs/verify/index-size.txt`).
- **External `cmp_rc=0`** against the certified reference container
  (`logs/verify/cmp-rc.txt`, `logs/verify/cmp.txt`, 27.75 s,
  `logs/verify/cmp-time.txt`). The reference SHA-256 is the same pin
  (`logs/verify/reference.sha256`).
- Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
  (50,180 B) is byte-identical to W47's plan (`cmp` rc 0); trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) is byte-identical to W37/M5/W45/W47.

## 3. Geometry, policy and contract evidence

Raw lines are in `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, `logs/journal.json`, `logs/groups.ndjson`,
`logs/contexts.txt`, `logs/chunks.txt`, `logs/journal-checks.txt`.

- **Default geometry and capacity**:
  `RANGE_NATIVE_PLAN_CAPACITY workers=256 descriptors=84966237833
  grant=1073741824 slots=22105725 requested_target=100000000
  capacity_target=16579293 target=16579293 action=clamp`;
  `RANGE_NATIVE_POOL lanes=256 slot_cap=22104849
  total_slot_capacity=5658841344 arena_bytes_per_lane=1061032752
  marks_window_bytes_per_lane=2806992 posting_extent=162447153728
  posting_ram=0 grant_per_lane=1073741824 workers=256`;
  `RANGE_NATIVE_CAPACITY slots=22104849 ... budget_bytes=1073741819
  workers=256`.
- **Wide-lane policy / paged construction**:
  `PFP_WIDE_LANE_POLICY version=1 mode=one_thread_per_lane lane_threads=1
  pool_lanes=256 shared_structures=charged_once_across_pool
  construction_credit=adaptive_root_team
  parallel_route_pool=team_unless_explicit_cap default_activation=ACTIVE`;
  `PFP_ROUTE_CONSTRUCTION_POLICY version=1 wide_lane=1 root_bands=1404
  team=256 wave_mode=1 max_children=513 frontier_source=adaptive
  frontier_frames=6898 page_source=adaptive cache_pages=6 page_bytes=1314816
  window_credit_bytes=7888896 work_required_bytes=48090720 ...`;
  `PFP_ROUTE_CONSTRUCTION phase=final ... mode=wave bands_in=1404
  bands_out=10171 team=256 pages_in=22 pages_frontier=108 pages_out=159
  frontier_reserved=6898 frontier_peak=737 wave_peak=737 ...`.
- **Lookahead / parallel Route**:
  `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128 generations=3 bin_cap=513
  parents=1653 passes=1653 stops=475 open_windows=3 gen_fallbacks=207
  digit_fallbacks=1175 extra_decodes=475 ...`;
  `PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256
  credit_budget_min=1017638000 credit_configured=1017638000
  credit_peak=1017709840 waves=210 max_wave=730 window=8 windows=471
  max_window=8 extent_reserve_peak=4992909080 extent_credit=0 splits=2315
  jobs=592640 log_events=32 fallback=0` (pool=team; no `PFP_ROUTE_POOL` env).
- **W48 staging active**:
  `PFP_ROUTE_OCCUPANCY team=256 root_encode_lanes=89 ... refine_decode_cpu_s=
  122384.875433 refine_decode_wall_s=1049.378342
  refine_encode_cpu_s=129245.562298 refine_encode_wall_s=1102.233967
  refine_encode_batches=595 refine_encode_threads_min=6 refine_waves_min=1
  refine_waves_singletons=204 refine_encode_direct=0` (batches > 0, direct
  fallback 0). W48 encode read staging is in the unconditional lookahead path;
  the current default also logs W49 overlap accounting.
- **One Route build**: exactly one `RANGE_FRAG_ROUTE_BUILD builds=1
  wall_s=2762.964204 cpu_s=300563.099751 maxrss_kib=215298072`;
  `RANGE_FRAG_ROUTE_PHASES view_s=203.594757 route_s=2558.187692
  root_census_s=15.275564 root_plan_s=4.998309 root_encode_s=343.404877
  refine_s=2187.763754 refine_decode_s=1049.378342
  refine_encode_s=1102.233967 ... refine_parents=2315 refine_steps=11566
  refine_splits=2315 refine_write_offsets=173378553358 final_bands=10171
  max_depth=555 posting_extent=162447153728 posting_peak=162447153728
  posting_ram=0 workers=256`. Plan: `RANGE_FRAG_PLAN n=100000000001
  m=3181334488 jobs=10171 ranges=512 requested=512 target=100000000`;
  `RANGE_FRAG_PLAN_PHASES plan_s=40.785393 ... parallel_workers=256
  max_in_flight=256`.
- **Paged Route directory + shared immutable plan**:
  `PFP_ROUTE_DIRECTORY phase=publish version=1 magic=XRPAGED1 bands=10171
  team=256 pages=159 page_bytes=1314816 file_bytes=209059840
  flat_metadata_bytes=208790288 ... digest=667bf1b005d9a256 lexical_order=1`;
  `PFP_ROUTE_DIRECTORY phase=final ... plan_builds=1 plan_adopts=256
  plan_jobs=10171 plan_resident_bytes=0 plan_from_bands=1
  digest=667bf1b005d9a256`; `RANGE_NATIVE_SHARED_PLAN mode=immutable
  source=fit_only_bands jobs=10171 resident_bytes=0 ... slots=22104849
  scans=0 exact=0 decodes=84966237833 publishes=1`.
  (Observed differences vs W47: `plan_adopts=256` vs 512, `PFP_ROWS_FLOOR
  phase=emit` and `RANGE_NATIVE_LANE_BUDGET` 257 lines vs 513, consistent with
  the W49 256-credit streaming schedule (`ready_credit=256`,
  `scan_window=256`); plan, boundaries, per-range chunks and output are
  unchanged.)
- **One-expansion primary grid**: `ONE_EXPANSION_GRID enabled=1 ranges=512
  checked=512 fallback=0 primary_wires=512 exact_jobs=0 exact_desc=0
  exact_mass=0 rows=100000000001 local_runs=31381597779
  closed_runs=31381597694 ownership=1 m11_samples_seed=490337464
  position_reads=0 cache_verify_mismatches=0 ... grid_cpu_s=339659.881181
  cert_ops=2589075429 cert_bytes=6362668980 cert_cpu_s=2886.123273`;
  `PFP_WIRES_RUN_CERT parallel=1 threads=256 wall_s=20.646987
  cpu_s=2886.123273 ops=2589075429 after_head=2062573925
  bytes=6362668980`. `closed_runs=31381597694` equals Wires `runs` and chunk
  writer `events`; stride-64 seed `(31381597694-1)//64+1=490337464` matches
  `m11_samples_seed`.
- **W49 bounded overlap active**: `PFP_WIRES_RUN_POLICY version=1
  schedule=lpt lanes=256 ranges=512 ready_credit=256 scan_window=256
  cert_threads=256 stream=1 bounded_queue=1 default_activation=ACTIVE`;
  `RANGE_FRAG_OVERLAP ranges=512 lanes=256 scans=512 emits=512
  rows=100000000000 order_calls=10171 order_desc=84966237833
  expand_rows=100000000000 order_s=360628.170509 expand_s=586967.897890`;
  `RANGE_FRAG_OVERLAP_PHASES schedule=lpt stream_wall_s=7536.243485
  scan_wall_sum=728421.693655 emit_wall_sum=957483.412534
  lane_occupancy=0.873853 ... first_emit_start_s=1631.328733
  last_scan_end_s=5685.748698 last_emit_end_s=7518.416914
  overlap_s=4054.419965 emit_before_all_scans=475 pending_peak=256
  ready_queue_peak=231 credit_hits=46 scan_inflight_peak=256
  ready_credit=256 scan_window=256`; all 512 `RANGE_FRAG_SCAN` lines
  `retained=0 load=<133531720..186400877> overlap=1` (sum
  `84,966,237,833`), all 512 `RANGE_FRAG_RANGE` lines `overlap=1`;
  `RANGE_FRAG_RETAIN ranges=512 lanes=256 batches=1 oversize_batches=1
  slot_cap=22104849 total_slot_capacity=5658841344 retained_ranges=0
  nonretained_ranges=512 replayed=0 replay_rows=0`; no
  `PFP_WIRES_RUN_FALLBACK` or refusal lines. The retained fallback path is
  unchanged (all 512 ranges are oversize; `retained=0` evidence recorded).
- **One row expansion**: `RANGE_FRAG_WIRES ranges=512 runs=31381597694
  fresh=426 open=85 wires_s=7570.311038 ... order_calls=10171
  order_desc=84966237833 expand_rows=0 order_s=385768.297771
  expand_s=0.000000`; `RANGE_FRAG_WIRES_PHASES ... oversize_scan_s=7536.243485
  ... wires_s=7570.311038 lanes=256 ranges=512`; `RANGE_FRAG_RUN ranges=512
  lanes=256 rows=100000000000 order_calls=10171 order_desc=84966237833
  expand_rows=100000000000 order_s=360628.170509 expand_s=586967.897890
  wall_s=7536.243485`; scan 0 + run 100,000,000,000 = one expansion
  (`row_expansions=1`, `expanded_rows=100,000,000,000`).
- **Contexts**: 512/512 `full/range.<g>/context.stderr` contain one
  `SIDEBAND_TIME` and `text_at_calls=0`; `logs/contexts.txt` 512/512 ok=1.
- **No spool/temp/state/group leftovers**: zero files matching `rows.*`,
  `sideband.*`, `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`, `*.tmp`,
  `*.temp`, `*.tmp-range-fragment`, `.route-dir-*`; `full/range.*/scratch`
  empty; `state/` empty; no `group` artifact under `full/range.*`; no
  `*.tmp*` in scratch root (`logs/journal-checks.txt`).
- **Journal**: `format=xsa-range-fragment-v4`, `state=complete`, `ranges=512`,
  `writer_mode=chi-only`, `tail_contract=xsa-range-tail-v2`; `groups.count=512`;
  `groups.ndjson` 512 records g=0..511, every record `writer_mode=chi-only`
  with no `group` key and `basis_plan_sha256=d2c1b61d...`; identity
  `groups=512 workers=256 lanes=256 grant=1073741824 cap=1073741824
  target=100000000`; index/trailer/plan digests as above.
- **Compressed chi chunks**: 512/512 `ONE_EXPANSION_WRITER`
  (`state_ok=1 carry_ok=1`) and 512/512 `ONE_EXPANSION_CHUNK_MERGE`; totals
  `events=31381597694 ordinary=24185279296 deferred=59905 finish=3
  total=24185339204`; final chunk artifacts **369,287 chunks / 38,403,890,676
  B** vs raw 193,482,713,632 B (saved 155,078,822,956 B, 80.15%); per-range
  headers raw==unique, sum 24,185,339,204, mismatches 0. Assembly:
  `XSA_CHI_CHUNKS_LAYOUT fragments=512 raw=24185339204
  fragment_unique_sum=24185339204 chunks=369287 chunk_bytes=38403890676`;
  `XSA_CHI_CHUNK_MERGE fragments=512 chunks=369287 ranges=64 windows=32768
  max_active=512 ...`; `XSA_CHI_UNION_SORTED fragments=512 ranges=64
  raw=24185339204 distinct=24185339204 duplicates=0 ... external=1`;
  `BOUNDARY_FULL_M5 fragments=512 raw=24185339204 chi=24185339204 overlaps=0
  bytes=12194502226 union=external_sorted`; `SXI2_PASS
  bytes=69146841904 lite=1 members=10`; `RANGE_FOLD tails=512 ...
  bytes=2305821176 contract=xsa-range-tail-v2`.
- **Chunk verification/parity**:
  - `logs/verify/chunk-selfcheck.txt`: `CHUNK_SELFCHECK_PASS ranges=512
    raw=24185339204 unique=24185339204 chunks=369287 bytes=38403890676`
    (compiled from current `0158eb7a` header; rc 0; 12:52.45).
  - External file SHA-256 over all 512 `chi` files matches every
    `groups.ndjson` record (`files=512 unique=512 mismatches=0 bad=[]`,
    `logs/verify/chi-file-sha256-check.txt`); those 512 SHA-256 values are
    **512/512 identical to W47** (`logs/verify/matched-w47-byte-identical.txt`).
  - The plan is byte-identical to W47, so 111/512 range boundaries match
    W37/M5 (401 differ). Direct per-range canonical
    `chi_witness_chunks_test verify` on all **111 matched ranges: 111/111
    `exact=1`**, and `convert` outputs **111/111 `BYTE_IDENTICAL`** to our
    chunk files (`logs/verify/chunk-verify-matched.txt`,
    `chunk-convert-matched.txt`, rc 0). Global canonical parity is exact:
    `cmp_rc=0` on the 69,146,841,904 B output and byte-identical trailer/plan.

## 4. Phase timings and comparison with W47

All timings are from `logs/stages.stderr`, `logs/assemble.stderr`,
`logs/fold.stderr`, GNU time and file timestamps. **Do not conflate** the full
default pipeline wall with W47's range-only wall: the ordinary default command
also computes parse/phrases/inverse/vocab/columns in scratch before the
range-fragment helper starts. W47 used precomputed `--range-native-internal`
columns.

### 4.1 W57 full default pipeline (ordinary command)

| phase | W57 default | note |
|---|---:|---|
| GNU wall (start 04:54:35Z -> end 09:17:28Z) | **15,773 s** (`4:22:52`) | epoch delta; GNU 15,772 s |
| CPU user + sys / avg cores | 1,589,287.89 s / **100.76** | GNU 10076% |
| **pre-helper parse/vocab/columns setup** | **3,957.72 s** | separate; W47 skipped this |
| — parse columns (raw -> parse.u64/phrases.ref) | 1,108.18 s | `PFP_PARSE` phase sum 1,020.35 s |
| — id-parse / lift / inverse | 1,498.54 s | `PFP_LIFT_TIME total=1307.386 s` |
| — vocab (`VOCAB_WRITER buckets`, 117,967,420,633 B) | 986.23 s | `PFP_VOCAB k=2,062,573,925` |
| — post-vocab column finalize / handoff | 364.77 s | to helper start 06:00:32.7Z |
| **range-fragment portion (helper start -> end)** | **11,815.28 s** | 0.9728x W47 range-only |
| — helper run-native (`RANGE_NATIVE_SELF`) | 10,456.826 s | |
| — View (`PFP_VIEW_PHASES`) | 198.971 s | census 34.656 / scatter 61.167 / plcp 100.776 / rmq 1.814; scratch 74,363,693,677 B |
| — Route build (`builds=1`) | **2,762.964 s** | view 203.595 / route 2,558.188 / root_x 343.405 / refine 2,187.764 |
| — plan phase (`RANGE_FRAG_PLAN_PHASES`) | 40.785 s | jobs 10,171 / ranges 512 |
| — Wires+Run (W49 overlap session wires phase) | **7,616.153 s** | overlap stream wall 7,536.243; Wires line 7,570.311; Run line 7,536.243 |
| — session wall (`RANGE_FRAG_SESSION_PHASES`) | 10,423.539 s | plan 40.786 + wires 7,616.153 |
| **post-helper tail** | **1,358.45 s** | after helper exit 08:54:49.55Z |
| — helper exit wait | 21.20 s | |
| — fold (`RANGE_FOLD tails=512`) | 321.72 s | trailer 2,305,821,176 B |
| — gap to assembly | 7.05 s | |
| — assemble (`RANGE_FRAG_ASSEMBLE_PHASES`) | **853.31 s** | assemble+hash/encode; m5 union; `SXI2_PASS` |
| — hash (assemble -> journal.json) | 51.57 s | |
| — group journal/checkpoint | 52.50 s | |
| — finish/cleanup | 51.10 s | |

### 4.2 Comparison (honest, shared-host observation)

| quantity | W57 default full 100 GB | W47 full 100 GB wide256+accounting | ratio / note |
|---|---:|---:|---|
| full pipeline wall | **15,773 s** | n/a (W47 range-only 12,145.520 s) | includes 3,957.72 s prep; vs W47 range-only = 1.2987x; vs 6,606 s budget = **2.3877x** |
| pre-helper setup | **3,957.72 s** | 0 s (internal columns) | 0.5991x one-day budget |
| range-fragment portion | **11,815.28 s** | **12,145.520 s** | **0.9728x** (-330.24 s); vs budget **1.7886x** |
| helper run-native | 10,456.826 s | 10,773.833 s | 0.9706x |
| Route build | 2,762.964 s | 2,969.348 s | 0.9305x |
| Wires + Run (effective) | 7,616.153 s session wires (overlap stream 7,536.243 s) | 7,704.447 s session wires+run (RANGE_FRAG Wires+Run 7,666.549 s) | 0.9885x session / 0.9830x stream vs W47 line sum |
| fold | 321.72 s | 305.315 s | 1.0537x |
| assembly (+hash) | 853.31 s (hash 51.57 s) | 717.906 s (hash 48.216 s) | 1.1886x |
| post-helper tail | 1,358.45 s | 1,087.215 s | 1.2495x |
| CPU total / avg cores | 1,589,287.89 s / 100.76 | 1,368,192.70 s / 112.65 | shared-host |
| GNU max RSS / PSS peak | 458,183,784 / 458,146,908 KiB | 445,751,884 / 445,813,416 KiB | 1.0278x / 1.0277x |
| PSS anon / file peak | 261,094,428 / 213,410,818 KiB | 248,411,240 / 213,410,305 KiB | file peak ~same |
| load1 sampled first/peak/last | 8.05 / **379.14** / 12.84 | 45.23 / 268.09 / 50.75 | shared host contention |
| work disk (`range-fragment`) / output | 114,312,879,793 / 69,146,841,904 B | 114,312,836,871 / 69,146,841,904 B | +42,922 B work |
| retained work + output | 183,459,721,697 B | 183,459,678,775 B | +42,922 B |

Plan/job/band geometry is **identical to W47** (`jobs=10,171`, `bands_in=1,404`,
`final_slots=22,104,849`, `plan_sha=d2c1b61d...`, `max_depth=555`,
`refine_parents=2,315`, `refine_steps=11,566`, `refined_offsets=173,378,553,358`);
all 512 boundaries and chunk SHA-256s are identical to W47. The group log and
journal file hashes differ because W49 records a different `basis_wires_sha256`
and the paths/run-specific values differ; the chunk content hashes and output
are identical. The default ordinary path therefore preserves exact output while
running the promoted W47/W48/W49 stack with **no private env/flags**.

### 4.3 Disk and host

- Work disk at end (`work/range-fragment`): **114,312,879,793 B** (`du -sm`
  109,030 MB): `full` 44,150,321,253 B (chunk `chi` 38,403,890,676 B + tails
  4,253,784,272 B + carries + writer stderr/logs), `fragments` 66,806,580,693 B,
  `wires` 299,545,120 B, `carries` 748,864,288 B, `trailer` 2,305,821,176 B,
  `logs` 584,153 B, `state` 0 B.
- Output `out/index` **69,146,841,904 B** (hardlink to scratch/index); retained
  work + output **183,459,721,697 B**. Full scratch including ordinary column
  setup **401,830,282,422 B** (`du -sb`; columns 218,370,548,689 B + work
  114,312,879,793 B + hardlinked index 69,146,841,904 B + directory accounting).
- Free `/mnt/nvme1n1` before 7,558,080,339,968 B -> min sampled
  6,975,581,085,696 B -> after 7,156,230,766,592 B. Free `/mnt/nvme2n1` before
  5,255,808,503,808 B -> min 5,255,787,597,824 B (View scratch 74.36 GB) ->
  after 5,255,787,253,760 B (View scratch removed; read-only references only).

## 5. Differences vs W47 (reported, not hidden)

- Prep is included in the ordinary default command: parse/vocab/columns setup
  took **3,957.72 s (~66 min)**; W47 supplied precomputed columns via internal
  `--range-native-internal` and measured range-fragment only.
- W49 bounded overlap is active by default for this all-oversize 100 GB shape:
  `stream=1`, `ready_credit=256`, `overlap_s=4054.420`,
  `emit_before_all_scans=475`, `lane_occupancy=0.873853`; 257 emit/lane-budget
  floor lines and `plan_adopts=256` (vs W47 513 / 512). Plan, 512 range
  boundaries and all 512 chunk files are byte-identical.
- W48 occupancy counters are active: `refine_encode_batches=595`,
  `refine_encode_threads_min=6`, `refine_waves_singletons=204`,
  `refine_encode_direct=0` (W47 reported 2 batches / min 160 in its 1 GB
  preflight; W47 full receipt did not show W48 batches).
- Grid/cert CPU differ on the shared host (`grid_cpu_s=339659.881181` vs W47
  260656.304651; `cert_cpu_s=2886.123273` vs 1567.331822) while all counts
  (`grid_ops=2,589,075,429`, `cert_bytes=6,362,668,980`, `closed_runs`,
  `m11_seed`) and the output are exact.
- Assembly was 853.31 s vs W47 717.91 s (+18.9%), making post-helper tail
  1,358.45 s vs 1,087.22 s; shared-host load peaked at 379.14 (vs W47 268.09).

## 6. Verification, reproduce and artifacts

Run from the receipt root (or pass `--receipt .`):

```
python3 scripts/build_metrics.py
# optional chunk re-verification: scripts/verify_chunks.sh
python3 scripts/verify_w57.py --arm /mnt/nvme1n1/erikg/w57/100g-default --receipt .
python3 scripts/verify_bundle.py \
  --root /tmp/w57-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-ma4x2cqu/bundle \
  --expected 9103741135f08fe56ede7fc77d8992c314e434678fc96a2bee3615dd44580098 --name default
```

`logs/verification.txt`:
`W57_DEFAULT_FULL_100G_GATE_PASS identity=git0158eb7a+dirtyfalse+
bundle91037411+bin8665ff57 command=ordinary_default_no_private_env_flags
pin=312958d1f52a4793 size=69146841904 rc=0 cmp_rc=0
geometry=groups512/workers256/lanes256 slots22104849 target16579293
wide=ACTIVE pool=team256 lookahead=L128/G3/bin513 paged=1 shared_plan=1
route_builds=1 jobs=10171 bands_in=1404 frontier_reserved=6898
frontier_peak=737 one_expansion=checked512/primary_wires512/fallback0/
position_reads0 row_expansions=1 w48_staging=batches595/direct0
w49_overlap=stream1/ACTIVE/retained0/nonretained512/overlap_s4054.419965
chunks=369287/38403890676 raw=24185339204
contexts=512/512_text_at_calls0 journal=v4/chi-only/tail-v2/512_groups
chunk_selfcheck=512/512 matched_verify=111/111 matched_convert=111/111
wall_full_s=15773 prep_s=3957.724 range_fragment_s=11815.276
range_fragment_vs_w47=0.9728x full_vs_one_day=2.3877x
maxrss_kib=458183784 pss_peak_kib=458146908 load_peak=379.14`.

- Identity: `identity/` (build log/time, version.json/txt, xsa.sha256,
  MANIFEST-build.sha256, bundle-verify-default.txt, chi-tools.sha256,
  chi-unit-selftest logs, git-head.txt, git-status-before.txt).
- Run/monitor logs: `logs/` (`command.sh`, arm-time/stdout/stderr/rc, start/end
  UTC+epoch, PIDs, sampler/pss scripts and TSV samples, waiter.log, load/mem/
  free/concurrent before/after, `stages.stderr`, `assemble.stderr`,
  `fold.stderr`, `journal.json`, `groups.ndjson`, `range-plan.txt`,
  `ranges.txt`, `errors.log`, `checkpoint.journal`, `contexts.txt`,
  `chunks.txt`, `journal-checks.txt`, `disk-usage.txt`,
  `default-fast-stack-guard.log`, `verification.txt`).
- Verification artifacts: `logs/verify/` (`index.sha256`, `index-size.txt`,
  `reference.sha256`, `cmp-rc.txt`, `cmp.txt`, `sha-time.txt`, `cmp-time.txt`,
  `chunk-selfcheck.txt/.time.txt/.rc`, `chi-file-sha256-check.txt`,
  `matched-w47-byte-identical.txt`, `matched-ranges.txt`,
  `chunk-verify-matched.txt/.rc`, `chunk-convert-matched.txt/.rc`,
  `chi_chunks_selfcheck`).
- Scripts: `scripts/` (`verify_w57.py`, `verify_chunks.sh`, `build_metrics.py`,
  `verify_bundle.py`, `chi_witness_chunks_test`, `chi_chunks_selfcheck.cpp`,
  `chi_chunks_selfcheck.sha256`).
- Metrics: `metrics/metrics.json`.

## 7. Remaining default-path blockers / gaps

1. **One-day remains blocked**: full ordinary default pipeline is **15,773 s =
   2.3877x the 6,606 s budget**; the range-fragment portion alone is
   **11,815.28 s = 1.7886x** (slightly faster than W47's 1.8385x on a
   shared host), and the ordinary parse/vocab/columns setup adds **3,957.72 s =
   0.5991x** budget. Wires+Run overlap (session wires phase 7,616.153 s) is
   **1.153x** budget.
2. **Ordinary default includes full column setup** (raw -> parse/phrases/
   inverse/vocab) which W47 skipped with precomputed internal columns; any
   default-path one-day accounting must include that ~66 min (or cache/reuse
   columns explicitly in an approved product path).
3. **Range-partition caveat**: 401/512 boundaries differ from W37/M5 (plan
   `d2c1b61d...`, identical to W47), so per-range canonical M5 raw-chi verify/
   convert applies exactly to the **111/111** matched ranges; all 512 pass
   standalone chunk selfcheck, all 512 file SHA-256s are identical to W47's
   accepted chunks, and global canonical parity is proven by exact output
   `cmp_rc=0` and identical trailer/plan. A full per-range canonical check
   under the W47 partition would require regenerating raw chi under that
   partition (not done here).
4. **Shared-host timing**: load1 peaked at 379.14 during the run; wall/CPU/
   assembly deltas vs W47 are shared-host observations, not controlled
   speedups. Exactness, counters and hashes are deterministic and independently
   checked.
5. **No fresh 10 GB preflight in W57**: W57 ran the direct fresh full 100 GB
   arm as allowed (W56 already has exact ordinary 100 MB/1 GB preflights); no
   W57 10 GB pin is claimed. The W56-final leftover 10 GB output in
   `/mnt/nvme1n1/erikg/w56-final/10g-default` was not used as W57 evidence
   (different binary identity/interrupted logs).
6. **Inherited blockers unchanged**: Pile working disk/repair cap and one-day
   wall remain as tracked; no production/default/Lean/Emender/Tier-2/
   Architecture-B changes were made here.
