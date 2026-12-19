# W47: full 100 GB exact product gate at workers=lanes=256 with W46 private wide-lane accounting

Base: `main` `09011d7461ad51441bb655ff179265fd5b445cbe` ("docs: record W45
wide256 exact gate"). Isolated worktree only; **no production code edits**;
receipt commit only; no push/merge; no Emender/Tier-2/Architecture-B edits. No
accepted M5/W37/W44/W45/W46 artifact was overwritten, deleted, or modified
(read-only `stat`/`cmp`/reference paths only). W47 stays on the W37 two-pass
production shape with all four W37 gates active
(`ONE_EXPANSION_PROTOTYPE`, compressed chi chunks, parallel Route + lookahead,
paged Route directory/construction) **plus the W46 private compile gate**
`XSA_BUILD_WIDE_LANE_ACCOUNTING=1` (`-DPFP_WIDE_LANE_ACCOUNTING`) and runtime
env `PFP_WIDE_LANE_ACCOUNTING=1`. No explicit
`PFP_ROUTE_CONSTRUCTION_FRONTIER` or `PFP_ROUTE_POOL` control was used: the W46
adaptive policy resolved `frontier_frames=6898` (from `root_bands=1404`),
`cache_pages=6`, `window_credit_bytes=7,888,896`, `work_required_bytes=
48,090,720` and `parallel pool=team=256`. The carry-ordered fused gates
(`ONE_EXPANSION_FUSED_OVERSIZE` / `ONE_EXPANSION_FUSED_MULTIRANGE`) were **not**
used.

## 0. Result in one paragraph

The full 100 GB width-256 gate **completed with `rc=0`** using only the W46
private wide-lane accounting policy (no explicit frontier/pool controls): exact
canonical output pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, size
**69,146,841,904 B**, external `cmp_rc=0`, 512/512 contexts
`text_at_calls=0`, no spool/temp/state/group leftovers, journal
v4/chi-only/tail-v2 with 512 group records, exactly one Route build
(`builds=1`, wall **2,969.347960 s**), one row expansion
(`0 + 100,000,000,000`), 512/512 valid chunk files (369,287 chunks,
38,403,890,676 B) with exact reconciliation, and paged Route
directory/construction/shared immutable plan active (`bands=10,171`,
`plan_builds=1`, `plan_adopts=512`, `frontier_source=adaptive`,
`frontier_reserved=6898`, `frontier_peak=737`, `cache_pages=6`, `pool=256`).
GNU wall was **3:22:25 (12,145 s)**, CPU **1,368,192.70 s (1,294,395.97 user
+ 73,796.73 sys; 112.65 avg cores)**, GNU/helper max RSS **445,751,884 KiB
(~425.1 GiB)**, sampled PSS peak **445,813,416 KiB** (anon peak 248,411,240
KiB, file peak 213,410,305 KiB), work disk **114,312,836,871 B**, output
**69,146,841,904 B**. The wide-accounting plan geometry is recovered versus W44
and larger than both W37 and W45 (prelim slots 22,105,725 / final slots
22,104,849 vs W45 11,294,720/11,160,739 and W37 18,243,776/18,191,360;
capacity target 16,579,293 vs W45 8,471,040 and W37 13,682,832; jobs/bands
**10,171** vs W45 20,030 and W37 12,372; plan sha `d2c1b61d...` vs W45
`5afee243...` and W37 `dfdc4285...`; 111/512 range boundaries identical to
W37/M5 and 49/512 to W45), while the output pin and trailer
(`ad23d48b...`, 2,305,821,176 B) are exact. Wall is **0.7890x W37** (21.1%
faster) and **0.8487x W45** (15.1% faster), but still **1.8385x the 6,606 s
one-day 100 GB-equivalent budget** (Wires+Run 7,666.5 s = 1.1605x budget).
**Default activation of wide accounting remains NO-GO**; this receipt changed
no production code or defaults.

## 1. Gates and identity

Fresh gated build from clean `git=09011d7461ad51441bb655ff179265fd5b445cbe`
(`dirty=false` at build; receipt files were added only after identity capture),
`CARGO_TARGET_DIR=/tmp/w47-target-gated`, with all four W37 private compile
gates plus W46:

```
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
XSA_BUILD_WIDE_LANE_ACCOUNTING=1
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

`xsa/build_tools.py` maps these to `-DONE_EXPANSION_PROTOTYPE`,
`-DPFP_PARALLEL_ROUTE_REFINE`, `-DPFP_COMPRESSED_CHI_CHUNKS`,
`-DPFP_PAGED_ROUTE_DIRECTORY`, `-DPFP_WIDE_LANE_ACCOUNTING`. Build wall
**4:24.36** (user 411.92 s, sys 37.51 s, max RSS 3,277,376 KiB;
`identity/build-gated.time.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=09011d7461ad51441bb655ff179265fd5b445cbe dirty=false source_sha256=99b4bf1c338bb6cd17a59b7efe9f14e1ee45ccc6276a035243ced27ce9c7ff98 bundle=759d34eb78392c5c994d3f2feb1024f8eac8bfa0d4ebd9974856786637226c58` |
| binary SHA-256 | `291bbc7d4621dd07ab47c23e65d4bf655182458b6a2d0c2f09a5d002b5889ae7` |
| bundle (SHA-256 of MANIFEST) | `759d34eb78392c5c994d3f2feb1024f8eac8bfa0d4ebd9974856786637226c58` |
| manifest verify | 49 files checked, 0 mismatches, `manifest_matches_expected True` (`identity/bundle-verify-gated.txt`) |
| source/build logs | `identity/version.json`, `identity/version.txt`, `identity/xsa.sha256`, `identity/MANIFEST-build.sha256`, `identity/build-gated.log`, `identity/build-gated.time.txt`, `identity/git-head.txt`, `identity/git-status-before.txt` |

`chi_witness_chunks_test` was compiled from this main with
`-DPFP_COMPRESSED_CHI_CHUNKS` (`g++ -std=c++17 -O2`, SHA-256
`2431fc88191cba84c7f726cb0bd0c11ddd9b4d5d5a264b284e732ee9519ce84a`, same
binary hash as W44/W45) and its selftest passed:
`CHI_CHUNKS_SELFTEST_PASS roundtrips=108 determinism=136 queries=2400
refusals=22 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025
cursor_merges=7060 append_merges=6 append_determinism=4`
(`identity/chi-unit-selftest.stdout.log`).

## 2. Runtime environment and adaptive wide-lane policy

Every preflight and the full gate used the W37 two-pass runtime envs plus
`PFP_WIDE_LANE_ACCOUNTING=1`, **without** explicit
`PFP_ROUTE_POOL`/`PFP_ROUTE_CONSTRUCTION_FRONTIER`:

```
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 \
       PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 \
       PFP_PAGED_ROUTE_DIRECTORY=1 PFP_WIDE_LANE_ACCOUNTING=1
unset ONE_EXPANSION_FUSED_OVERSIZE ONE_EXPANSION_FUSED_MULTIRANGE \
      PFP_ROUTE_POOL PFP_ROUTE_CONSTRUCTION_FRONTIER \
      PFP_ROUTE_CONSTRUCTION_PAGES PFP_ROUTE_CONSTRUCTION_CREDIT \
      PFP_ROUTE_CONSTRUCTION_WORK_CREDIT
```

No `PFP_ROUTE_CREDIT`, `PFP_ROUTE_EXTENT_CREDIT`, or fused envs were set.

Observed policy lines on the full arm (`logs/stages.stderr`):

```
PFP_WIDE_LANE_POLICY version=1 mode=one_thread_per_lane lane_threads=1
  pool_lanes=256 shared_structures=charged_once_across_pool
  construction_credit=adaptive_root_team
  parallel_route_pool=team_unless_explicit_cap default_activation=NO-GO
PFP_ROUTE_CONSTRUCTION_POLICY version=1 wide_lane=1 root_bands=1404 team=256
  wave_mode=1 max_children=513 frontier_source=adaptive frontier_frames=6898
  page_source=adaptive cache_pages=6 page_bytes=1314816
  window_credit_bytes=7888896 work_required_bytes=48090720
  frontier_root_mult=4 frontier_child_mult=2 frontier_team_mult=1
  page_credit_cap_bytes=8388608
PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256 ... fallback=0
```

- **Adaptive frontier** resolved from `root_bands=1404`: `4*1404 + 2*513 + 256
  = 6898` frames (clamped 1024..65536; not the fixed 1024 that refused W44).
  Observed construction `frontier_peak=737`, `wave_peak=737` — below both the
  6898 reserve and the old 1024 default; no frontier/page/work/credit refusal
  occurred. (Honest reading: the adaptive reserve provides 9.4x headroom over
  the observed 737 peak; the lower peak itself is also a consequence of the
  wider slot/target geometry with fewer root/child bands than W44/W45.)
- **Adaptive page cache** resolved to **6 pages** for 1,314,816 B pages:
  `window_credit_bytes=7,888,896` stays under the declared 8 MiB page-credit
  cap while scaling page bytes with team; `pages_frontier=108` (ceil(6898/64)).
- **Work credit** `48,090,720 B` equals `work_required_bytes` on the resolved
  geometry; explicit credit/work refusals remain in code.
- **Parallel Route pool** defaulted to team: `PFP_ROUTE_PARALLEL team=256
  pool=256`, no explicit `PFP_ROUTE_POOL` cap (`fallback=0`). The W45 full
  receipt needed explicit `PFP_ROUTE_POOL=256` and
  `PFP_ROUTE_CONSTRUCTION_FRONTIER=4096`; no such controls were set here.
- **Rows/emit accounting**: 282 bounded route floors carry
  `construction_window=7888896 construction_working=48090720`; 513 emit floors
  and 513 `RANGE_NATIVE_LANE_BUDGET phase=prepare` lines carry
  `wide_lane=1 wide_lane_threads=1 wide_lane_pool=256
  shared_once_bytes=13215288 shared_lane_bytes=51623`
  (`shared_lane_bytes = ceil(13215288/256)`), `total_bytes=1073741819` under
  the 1 GiB/lane grant. Max route anonymous floor **57,164,656 B** (W45
  59,762,640; W37 15,236,624); max emit floor **9,038,671 B** (W45
  174,776,996; W37 52,003,748 — W46 charges shared emit structures once).
- All named refusals/fallbacks are absent on the completed run: zero
  `PFP_ROUTE_REFINE_REFUSED`, `PFP_ROUTE_DIRECTORY_REFUSED`,
  `PFP_ROUTE_CONSTRUCTION_REFUSED`, `PFP_ROUTE_LOOKAHEAD_REFUSED`,
  `PFP_WIDE_LANE_REFUSED`, `PFP_ROUTE_PARALLEL_FALLBACK`,
  `ONE_EXPANSION_GRID_FALLBACK`, `ONE_EXPANSION_GRID_UNSUPPORTED`.

## 3. Width-256 preflights (100 MB and 1 GB, exact pins, adaptive policy active)

Inputs/columns (read-only):
- 100 MB raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
  (100,000,503 B), map `.../inputs/map`, columns `/tmp/range-summary-100m/columns`.
- 1 GB raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
  (1,000,000,665 B), map `.../in/map`, columns
  `/mnt/nvme2n1/erikg/ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns`.

Both ran the W37 two-pass production shape (`--range-native-fragments`, all four
runtime gates plus `PFP_WIDE_LANE_ACCOUNTING=1`, no fused/pool/frontier env) with
`--range-native-groups 512 --range-native-workers 256
--range-native-expand-lanes 256 --range-native-grant 1073741824
--range-native-cap 1073741824`, pinned `taskset -c 0-255`; targets 400,000
(100 MB) and 4,000,000 (1 GB) as W44/W45 so job/range counts reach >=256.

| preflight | pin / size | rc | wall (s) | CPU s (user+sys) | avg cores | max RSS | lanes | ranges | target | slots prelim/final | capacity target | plan sha | frontier res/peak | cache/window |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|---|---|
| 100 MB | `ee8d83b1...` / 91,598,584 B **exact** | 0 | 13.75 | 1,425.63 (1,096.86+328.77) | 103.68 | 6,427,684 KiB (6.13 GiB) | 256 | 426 | 400,000 | 22,155,777 / 19,449,922 | 16,616,832 | `d61977ca...` | 1690 / 50 | 4 / 5,259,264 B |
| 1 GB | `5aa10bac...` / 846,903,896 B **exact** | 0 | 91.61 | 9,285.57 (8,118.36+1,167.21) | 101.36 | 48,254,656 KiB (46.0 GiB) | 256 | 394 | 4,000,000 | 22,105,725 / 22,104,955 | 16,579,293 | `d049b88a...` | 2182 / 55 | 4 / 5,259,264 B |

Preflight contract evidence (`logs/preflight-100m/`, `logs/preflight-1g/`):
- `lanes=256 workers=256`; `PFP_WIDE_LANE_POLICY` present; construction policy
  `wide_lane=1 frontier_source=adaptive page_source=adaptive`; one Route build
  (`builds=1`); paged directory publish/final active (`plan_builds=1`,
  `plan_adopts=256`, digests `0e8d8ee4...` 100 MB / `fb59fe06...` 1 GB); shared
  immutable plan `publishes=1`; `RANGE_NATIVE_PLAN_REFINE scans=0 exact=0`.
- 100 MB: 426/426 contexts `text_at_calls=0`; journal v4/complete/chi-only/
  tail-v2, groups 426; chunks 721 / 43,552,205 B, raw==unique 29,716,347,
  header mismatches 0; retained all 426; construction `mode=serial` with
  `PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings wire=120282736
  limit=532171393`, frontier 1690/peak 50, 4 cache pages / 5,259,264 B window,
  work 8,998,960 B, 426 final bands, depth 50, refine 115/366/115.
- 1 GB: 394/394 contexts `text_at_calls=0`; journal v4/complete/chi-only/
  tail-v2, groups 394; chunks 4,551 / 415,620,908 B, raw==unique 283,296,927,
  header mismatches 0; all 394 retained; construction `mode=wave`,
  `PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256 ... fallback=0`,
  frontier 2182/peak 55, 4 cache pages / 5,259,264 B window, work 47,864,352 B,
  394 final bands, depth 39, refine 63/287/63.
- Both pins and plan SHAs/trailers are identical to W44/W45/W46 width-256
  preflights (`d61977ca...`/`20bef2be...` and
  `d049b88a...`/`20b8b5ec...`); the wide-lane accounting changes slots,
  capacity targets, adaptive frontier/page/work credits exactly as W46's
  matrix recorded (W46 `w46_baseline` in `metrics/preflights.json` matches all
  slots/target/frontier/cache/work values). W45 baseline slots 16,792,295 /
  13,889,911 (100 MB) and 11,294,720 / 11,177,067 (1 GB) are recovered to
  22,155,777 / 19,449,922 and 22,105,725 / 22,104,955 respectively.

## 4. Full 100 GB gate (completed)

Exact command (`logs/command.sh`), fresh work/output under
`/mnt/nvme1n1/erikg/w47/100g-wide256`, `taskset -c 0-255` (verified
`Cpus_allowed_list: 0-255` on wrapper/time/xsa/helper), GNU `/usr/bin/time -v`,
detached under `setsid nohup` with wrapper/time/xsa/helper PID files, 60 s
sampler, 30 s smaps_rollup PSS sampler, and waiter:

```
taskset -c 0-255 /usr/bin/time -v -o .../logs/arm-time.txt \
  /tmp/w47-target-gated/release/xsa build \
  --pfp /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme2n1/erikg/m5-100g/columns \
  --range-native-work /mnt/nvme1n1/erikg/w47/100g-wide256/work \
  --range-native-fragments --range-native-groups 512 --range-native-workers 256 \
  --range-native-expand-lanes 256 --range-native-target 100000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha 312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542 \
  --expected-size 69146841904 \
  -o /mnt/nvme1n1/erikg/w47/100g-wide256/out/index
```

Inputs (verified read-only; identity in `logs/journal.json`):
- raw `/mnt/nvme2n1/erikg/pile-head100.txt`: 100,000,000,000 B,
  `de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd`.
- map `/mnt/nvme2n1/erikg/pilemap100`: `seps.bin` 66,494,092 B,
  `daab7cf7ab5772b3ef56ca32fe6428a8df5759ec962069aefb8325cda283f4d4`.
- columns `/mnt/nvme2n1/erikg/m5-100g/columns`: parse.u64 25,450,675,904;
  inverse 25,450,675,904; phrases.ref 49,501,774,200; vocab 117,967,420,633;
  histogram 2,048 (hashes in `logs/journal.json`).
- read-only canonical reference:
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  (69,146,841,904 B, sha256 `312958d1...`; not modified).

Host snapshot before arm: `Mem available 885,113,552,896 B` (total
1,081,957,724,160 B), free `/mnt/nvme1n1` 7,830,023,512,064 B, free
`/mnt/nvme2n1` 5,255,848,316,928 B, load `51.89 39.36 25.20` (shared host;
sampled load1 peak **268.09** at `2026-12-19T00:05:30Z`, external jobs + our
256 threads). Run UTC start `2026-12-18T21:25:00Z` → end
`2026-12-19T00:47:26Z`. PIDs: wrapper 3788424, `/usr/bin/time` 3788429, xsa
driver 3788430, helper `range_fragment` 3793968 (up to 512 xsa_finish children
at Run/assembly); waiter done `2026-12-19T00:47:37Z`.

### Exact result

- `rc=0`; `RANGE_FRAG_DONE index=/mnt/nvme1n1/erikg/w47/100g-wide256/out/index
  bytes=69146841904 sha256=312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542
  ranges=512 plan_sha256=d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`.
- External `sha256sum`: `312958d1...` (`logs/verify/index.sha256`), exact size
  69,146,841,904 B.
- **External `cmp_rc=0`** against the certified reference container
  (`logs/verify/cmp.txt`, `logs/verify/cmp-time.txt`, 21.36 s).
- Plan `d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8`
  (50,180 B) differs from W37's `dfdc4285...` (50,390 B) and W45's
  `5afee243...` (50,723 B) as expected from the wider slot/target geometry;
  trailer `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) is **byte-identical to W37/M5/W45**
  (`logs/verify/plan-trailer.sha256`).
- GNU time: **3:22:25 wall (12,145 s)**; user 1,294,395.97 s + sys 73,796.73 s
  = 1,368,192.70 CPU-s (**112.65 avg cores**, GNU 11264%); max RSS
  445,751,884 KiB (~425.1 GiB); minor/major faults 2,433,158,066 / 64,582,438;
  FS input/output 512 B blocks 1,305,228,256 / 2,491,524,456; exit status 0.
- Driver decomposition: helper session 10,775.461192 s, helper exit
  11,058.305038 s, post-helper tail 1,087.215341 s (fold 305.314940 +
  assemble 717.906247 + hash 48.215878 + group/context), coordinator total
  12,145.520379 s. Helper `RANGE_NATIVE_SELF`: wall 10,773.833282 s, user
  1,239,892.704019 s + sys 58,529.764659 s, maxrss 445,751,884 KiB, read
  434,095,382,528 B / write 1,199,044,751,360 B.

## 5. Contract checks

All asserted by `scripts/verify_100g.py`; raw output in
`logs/verification.txt`:

`FULL_100G_WIDE256_ACCOUNTING_GATE_PASS pin=312958d1... size=69146841904 rc=0
cmp_rc=0 workers=256 lanes=256 mode=wide_lane_accounting pool=team256
frontier_source=adaptive frontier_reserved=6898 frontier_peak=737 wave_peak=737
cache_pages=6 window_credit=7888896 work_credit=48090720 prelim_slots=22105725
final_slots=22104849 jobs=10171 bands=10171 capacity_target=16579293
plan_sha=d2c1b61d... trailer_sha=ad23d48b... contexts_text_at_zero=512/512
spool=0 state=0 group_artifacts=0 route_builds=1 route_floor_lines=283
route_bounded=282 emit_floor_lines=513 grid_checked=512 primary_wires=512
fallback=0 ownership=1 closed_runs=31381597694 m11_seed=490337464
scan_expand_rows=0 run_expand_rows=100000000000 row_expansions=1 retained=0
nonretained=512 ... chunk_selfcheck=512/512 matched_canonical_verify=111/111
matched_convert_byte_identical=111/111 matched_w45_byte_identical=49/49
boundary_diff_vs_w37=401/512 boundary_diff_vs_w45=463/512
global_canonical_cmp=0 wall_s=12145.0 cpu_s=1368192.7 avg_cores=112.65
maxrss_kib=445751884 pss_peak_kib=445813416
work_disk_bytes=114312836871 output_bytes=69146841904 budget_ratio=1.8385
...`

- **One Route build**: exactly one `RANGE_FRAG_ROUTE_BUILD builds=1
  wall_s=2969.347960 cpu_s=222428.563729 maxrss_kib=214271216`; zero
  `PFP_ROUTE_PARALLEL_FALLBACK` / `PFP_ROUTE_REFINE_REFUSED` /
  `PFP_ROUTE_DIRECTORY_REFUSED` / `PFP_ROUTE_CONSTRUCTION_REFUSED` /
  `PFP_ROUTE_LOOKAHEAD_REFUSED` / `PFP_WIDE_LANE_REFUSED` /
  `ONE_EXPANSION_GRID_FALLBACK` / `ONE_EXPANSION_GRID_UNSUPPORTED` lines.
- **Contexts**: 512/512 `full/range.<g>/context.stderr` contain one
  `SIDEBAND_TIME` and `text_at_calls=0`; `logs/contexts.txt` has 512/512 ok=1.
- **No spool/scratch**: zero files matching `rows.*`, `sideband.*`,
  `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`, `*.tmp`, `*.temp`,
  `*.tmp-range-fragment`, `.route-dir-*`; `full/range.*/scratch` empty;
  `state/` empty; no `group` artifact under `full/range.*`; 512
  `RANGE_FRAG_RANGE_RECORDED` driver lines (512/512).
- **Journal**: `format=xsa-range-fragment-v4`, `state=complete`, `ranges=512`,
  `writer_mode=chi-only`, `tail_contract=xsa-range-tail-v2`;
  `groups.count=512`; `groups.ndjson` has 512 records `g=0..511`, every record
  `writer_mode=chi-only` with no `group` key and
  `basis_plan_sha256=d2c1b61d...` (`logs/journal.json` 338,630 B;
  `logs/groups.ndjson` 539,391 B).
- **One row expansion**:
  - `RANGE_FRAG_WIRES ranges=512 runs=31381597694 fresh=426 open=85
    wires_s=4205.450186 order_calls=10171 order_desc=84966237833
    expand_rows=0 order_s=320602.960045 expand_s=0.000000`;
    `RANGE_FRAG_WIRES_PHASES oversize_scan_s=2622.288114 lanes=256` (compose
    0.508333, save 1.391476, replay 0).
  - `RANGE_FRAG_RETAIN ranges=512 lanes=256 batches=1 oversize_batches=1
    slot_cap=22104849 total_slot_capacity=5658841344 retained_ranges=0
    nonretained_ranges=512 replayed=0 replay_rows=0`.
  - 512/512 `RANGE_FRAG_SCAN` lines `retained=0`, load min 133,531,720 / max
    186,400,877 `> slot_cap=22104849`, sum 84,966,237,833.
  - `RANGE_FRAG_RUN ranges=512 lanes=256 rows=100000000000 order_calls=10171
    order_desc=84966237833 expand_rows=100000000000
    order_s=311453.962844 expand_s=465906.686209 wall_s=3461.098321`.
  - scan 0 + run 100,000,000,000 = **row_expansions=1**.
  - `ONE_EXPANSION_GRID enabled=1 ranges=512 checked=512 fallback=0
    primary_wires=512 exact_jobs=0 exact_desc=0 exact_mass=0
    rows=100000000001 local_runs=31381597779 closed_runs=31381597694
    ownership=1 m11_samples_seed=490337464 position_reads=0
    cache_verify_mismatches=0 ... grid_cpu_s=260656.304651
    cert_ops=2589075429 cert_bytes=6362668980 cert_cpu_s=1567.331822`.
    `closed_runs=31381597694` equals Wires `runs` and chunk writer total
    `events`; stride-64 seed `(31381597694-1)//64+1 = 490337464` matches
    `m11_samples_seed`.
- **Compressed chi chunks and reconciliation**:
  - 512/512 `ONE_EXPANSION_WRITER` (`state_ok=1 carry_ok=1`) and 512/512
    `ONE_EXPANSION_CHUNK_MERGE`; merge `ordinary/deferred/finish/raw/unique/
    chi_bytes` equals writer and `chi_bytes == full/range.g/chi` size.
    Sums: `events=31381597694 ordinary=24185279296 deferred=59905 finish=3
    total=24185339204`; 512/512 `XSA_FINISH_CHI_CHUNKS` phase-1 lines sum
    **369,285 chunks / 38,403,801,670 B** (deferred append adds the final 2
    chunks; final 369,287).
  - **Final chunk artifacts: 369,287 chunks, 38,403,890,676 B** vs raw u64
    bytes 193,482,713,632 (saved 155,078,822,956 B, 80.15%, ratio 5.038x).
    Per-range headers raw==unique, sum 24,185,339,204, mismatches 0.
  - `XSA_CHI_CHUNKS_LAYOUT fragments=512 raw=24185339204
    fragment_unique_sum=24185339204 chunks=369287 chunk_bytes=38403890676
    raw_bytes=193482713632 saved_bytes=155078822956`;
    `XSA_CHI_CHUNK_MERGE fragments=512 chunks=369287 ranges=64 windows=32768
    max_active=512 max_block_bytes=3840 cursor_buffer_credit_bytes=251658240
    budget_bytes=1006632960 reader_fds=512`;
    `XSA_CHI_UNION_SORTED fragments=512 ranges=64 raw=24185339204
    distinct=24185339204 duplicates=0 min_range=372504954 max_range=381246208
    external=1`; `BOUNDARY_FULL_M5 fragments=512 raw=24185339204
    chi=24185339204 overlaps=0 bytes=12194502226 union=external_sorted`.
  - **Chunk canonical verification**:
    - standalone `chi_chunks_selfcheck` validates all 512 chunk files
      (`Reader::verify_full`: header/body/unique checksums, strictly
      increasing/disjoint sequences, counts):
      `CHUNK_SELFCHECK_PASS ranges=512 raw=24185339204 unique=24185339204
      chunks=369287 bytes=38403890676` (`logs/verify/chunk-selfcheck.txt`,
      512/512 per-range `ok=1`, rc 0, 13:01.17).
    - 401/512 range boundaries differ from W37/M5 because the wide-accounting
      plan has 10,171 jobs/bands vs W37 12,372 (target 16,579,293 vs
      13,682,832; output pin and trailer still exact); 111/512 match W37/M5
      boundaries exactly. Direct per-range `chi_witness_chunks_test verify
      CHUNK M5_RAW_CHI` on those **111/111 matched ranges: all `exact=1`** and
      all **111/111 `convert` outputs `BYTE_IDENTICAL`** to the produced chunk
      files, and those 111 W47 chunk files are also **byte-identical to W37's**
      (`logs/verify/chunk-verify-matched.txt`, `chunk-convert-matched.txt`,
      `matched-w37-byte-identical.txt`).
    - 49/512 boundaries match W45 (463 differ); all **49/49 matched W45 chunk
      files are byte-identical** between W47 and W45
      (`logs/verify/matched-w45-byte-identical.txt`,
      `range-boundary-summary-w45.txt`).
    - For the differing ranges, e.g. range 0 (W47 rows 208,531,375 vs W37/M5
      206,087,647 and W45 200,191,189), per-range verify reports a raw-count
      mismatch against the M5 partition (`logs/verify/chunk-verify-mismatch-
      sample.txt`); this is a partition difference, not a chunk integrity
      failure (all 512 pass `chi_chunks_selfcheck`, and all 512 contribute to
      the exact output).
    - Global canonical parity is exact: assembly's external sorted union
      (`raw=distinct=24,185,339,204`, `duplicates=0`) is encoded into the m5
      member and the complete 69,146,841,904 B output container is
      byte-identical to the certified reference (`cmp_rc=0`), whose SHA-256 is
      the exact pin.
- **Parallel Route + lookahead + adaptive policy**:
  - `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128 generations=3 bin_cap=513
    parents=1653 passes=1653 stops=475 open_windows=3 gen_fallbacks=207
    digit_fallbacks=1175 extra_decodes=475 max_children=257
    look_bytes=3682304`.
  - `PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256
    credit_budget_min=1017638000 credit_configured=1017638000
    credit_peak=633221120 waves=210 max_wave=730 window=8 windows=471
    max_window=8 extent_reserve_peak=4992909080 extent_credit=0 splits=2315
    jobs=592640 log_events=32 fallback=0`.
  - `PFP_WIDE_LANE_POLICY ... pool_lanes=256 ... default_activation=NO-GO`;
    `PFP_ROUTE_CONSTRUCTION_POLICY ... wide_lane=1 root_bands=1404 team=256
    frontier_source=adaptive frontier_frames=6898 page_source=adaptive
    cache_pages=6 ... window_credit_bytes=7888896
    work_required_bytes=48090720`.
- **Paged Route directory + construction + shared immutable plan**:
  - `PFP_ROUTE_DIRECTORY phase=publish version=1 magic=XRPAGED1 bands=10171
    team=256 page_bands=64 pages=159 page_bytes=1314816 file_bytes=209059840
    flat_band_bytes=488208 flat_layout_bytes=208302080
    flat_metadata_bytes=208790288 cache_pages=8 credit_bytes=10518528
    plan_cache_jobs=4096 fd_used=1 fd_peak=2 digest=667bf1b005d9a256
    lexical_order=1 publish_s=0.892523 released_bytes=208790288`.
  - `PFP_ROUTE_DIRECTORY phase=final version=1 bands=10171 pages=159
    page_bytes=1314816 file_bytes=209059840 flat_metadata_bytes=208790288
    cache_pages=8 credit_bytes=10518528 lookups=154098 page_hits=120213
    page_loads=33885 evictions=33877 page_read_bytes=44552540160
    max_cached_pages=8 pinned_peak_bytes=10518528 verify_pages=0 fd_used=1
    fd_peak=2 plan_builds=1 plan_adopts=512 plan_jobs=10171
    plan_resident_bytes=0 plan_from_bands=1 digest=667bf1b005d9a256`.
  - `PFP_ROUTE_CONSTRUCTION phase=final version=1 magic=XRCONS01 mode=wave
    bands_in=1404 bands_out=10171 team=256 page_bands=64 pages_in=22
    pages_frontier=108 pages_out=159 page_bytes=1314816 payload_bytes=1313792
    file_extent_bytes=379985920 touched_bytes=253763584 cache_pages=6
    credit_bytes=7888896 window_credit_bytes=7888896
    work_credit_bytes=48090720 work_required_bytes=48090720
    frontier_reserved=6898 frontier_peak=737 wave_peak=737 lookups=78548
    page_hits=77272 page_loads=1105 evictions=1270
    page_read_bytes=1452871680 page_write_bytes=715259904 pages_written=544
    max_cached_pages=6 cached_peak_bytes=7888896 pinned_peak_bytes=0 fd_used=1
    fd_peak=1 input_digest=d9dca07f85c650b5 output_digest=0e3a032404dd88cb
    order_digest=3cf0bac23a46196d bounded_floor_bytes=57083184
    lexical_order=1`.
  - `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=10171
    resident_bytes=0 plan_cache_jobs=4096 plan_cache_credit=294912
    plan_tail_credit=72 plan_tail_bytes=0 slots=22104849 scans=0 exact=0
    decodes=84966237833 publishes=1`.
  - `RANGE_NATIVE_POOL lanes=256 slot_cap=22104849
    total_slot_capacity=5658841344 arena_bytes_per_lane=1061032752
    total_arena_bytes=271624384512 marks_window_bytes_per_lane=2806992
    total_marks_window_bytes=718589952 margin_bytes_per_lane=8388608
    total_margin_bytes=2147483648 posting_extent=162447153728 posting_ram=0
    grant_per_lane=1073741824 workers=256`; `RANGE_NATIVE_CAPACITY
    slots=22104849 ... budget_bytes=1073741819 ... workers=256`.
  - Route floor: 283 `PFP_ROWS_FLOOR phase=route` lines (282 carry
    `construction_window=7888896 construction_working=48090720`), max route
    anonymous floor **57,164,656 B** (W45 568 lines / max 59,762,640 B; W37 487
    lines / max 15,236,624 B). 513 bounded emit floor lines max anon
    **9,038,671 B**, all with `directory_window_bytes=10518528
    shared_plan_cache_bytes=294912 shared_plan_tail_bytes=72 wide_lane=1
    wide_lane_threads=1 wide_lane_pool=256 shared_once_bytes=13215288
    shared_lane_bytes=51623`.
- **Assembly/fold**: `RANGE_FOLD tails=512 bytes=2305821176
  contract=xsa-range-tail-v2`; `BOUNDARY_ASSEMBLE_PROFILE total_s=717.749920
  ... chi_generate_s=90.800554 chi_count_s=38.183960 chi_encode_s=80.129249
  ... payload_bytes=29247940928 directory_bytes=490337472 blocks=30646092
  m11=490337464 m12=30646092 m13=862898581 chi_raw=24185339204
  chi_distinct=24185339204 chi_overlaps=0 chi_runs=512 lanes=256`;
  `RANGE_FRAG_ASSEMBLE_PHASES assemble_s=717.756859 ranges=512
  bytes=69146841904`; `RANGE_FRAG_ASSEMBLE_HASH bytes=69146841904
  assemble_wall_s=717.906247 hash_wall_s=48.215878`; coordinator
  `helper_ran=1 group_hash_wall_s=14.241453 group_commit_wall_s=0.059516
  group_hash_workers=8 group_hash_batches=16 group_hash_files=2048
  group_hash_bytes=110208851897 post_helper_tail_s=1087.215341
  total_wall_s=12145.520379`.

## 6. Phases, wall/CPU/RSS/PSS, work disk and output

| quantity (seconds unless noted) | W47 full 100 GB wide256 + W46 accounting | W45 full 100 GB wide256 + controls | W37 full 100 GB combined (64-wide) |
|---|---:|---:|---:|
| GNU wall | **12,145** (3:22:25); coordinator 12,145.520 | 14,310 (3:58:30) | 15,394 (4:16:33) |
| CPU user + sys | **1,368,192.70** (1,294,395.97 + 73,796.73) | 1,408,577.37 | 679,426.46 |
| average cores (CPU/wall) | **112.65** (GNU 11264%) | 98.43 | 44.14 |
| max RSS (GNU / helper) | **445,751,884 KiB (~425.1 GiB)** | 352,541,284 KiB (~336.3 GiB) | 258,916,512 KiB (~246.9 GiB) |
| PSS peak / anon peak / file peak (30 s smaps_rollup) | **445,813,416 / 248,411,240 / 213,410,305 KiB** | 352,823,415 / 155,142,576 / 213,410,392 KiB | no dedicated sampler (phase lines only) |
| threads / children peak | 1280 threads; 512 `xsa_finish` children (sum child RSS peak 56,045,788 KiB) | 1280 / 512 | helper lanes 64 + range children |
| pre-helper / helper session / post-helper tail | 282.844 / 10,775.461 / 1,087.215 | 230.17 / 13,012.644 / 1,068.158 | 206.213 / 14,156.995 / 1,030.239 |
| View total / scratch | **195.308977** (census 37.670904 / scatter 54.725756 / plcp 98.955795 / rmq 1.794967); scratch 74,363,693,677 B; route build view_s 200.249549 | 195.008 s / 74,363,693,677 B | 182.628 s / 74,363,693,677 B |
| Route build `builds=1` wall / CPU / maxrss | **2,969.347960 / 222,428.563729 / 214,271,216 KiB** | 4,530.322575 / 288,160.928494 | 2,624.894590 / 85,333.790278 |
| Route phases view/route/refine | 200.249549 / 2,768.614251 / 2,335.791695 (decode 955.367507, encode 1,343.773806) | 202.662 / 4,326.456 / 3,875.031 | 188.396 / 2,436.349 / 2,003.001 |
| radix w / buckets / ranges / max_bucket / depth_passes | 555 / 247,681 / **10,171** / 16,571,523 / 554 | 792 / 444,137 / 20,030 / 8,470,792 / 791 | 619 / 319,863 / 12,372 / 13,675,619 / 618 |
| refine parents / steps / splits | 2,315 / 11,566 / 2,315 | 4,953 / 23,666 / 4,953 | 3,053 / 14,399 / 3,053 |
| refined_offsets / root_offsets | **173,378,553,358** / 84,966,237,833 | 213,675,337,351 / 84,966,237,833 | 192,390,850,170 / 84,966,237,833 |
| census / posting_read / posting_extent (peak) | 625,597,046,982 / 348,821,989,184 / **162,447,153,728** (`posting_ram=0`) | 713,466,120,350 / 455,719,681,864 / 172,223,024,360 | 615,677,256,261 / 386,468,624,272 / 166,727,913,296 |
| slots preliminary -> final (capacity target) | 22,105,725 -> **22,104,849** (16,579,293) | 11,294,720 -> **11,160,739** (8,471,040) | 18,243,776 -> **18,191,360** (13,682,832) |
| plan phase (`RANGE_FRAG_PLAN_PHASES`) | 42.753921; edge_peeks 511; parallel_workers 256; max_in_flight 256 | 36.155; 511; 256; 256 | 48.353; 511; 64; 64 |
| Wires (`RANGE_FRAG_WIRES`/phases) | **4,205.450186** (oversize_scan 2,622.288114; lanes 256) | 4,903.644880 (oversize_scan 2,568.469087) | 5,637.515386 (oversize_scan 4,256.813) |
| Wires order_s / expand_s / runs | 320,602.960045 / 0.000000 / 31,381,597,694 | 310,510.287423 / 0 / 31,381,597,694 | 158,182.848 / 0 / 31,381,597,694 |
| Run wall_s / order_s / expand_s / rows | **3,461.098321** / 311,453.962844 / 465,906.686209 / 100,000,000,000 | 3,462.540145 / 310,912.970606 / 471,187.166200 | 5,792.144719 / 163,107.931020 / 183,298.631448 |
| Session phases plan/wires/run/session_wall | 42.754736 / 4,243.040821 / 3,461.405981 / **10,720.938011** | 36.155 / 4,929.237 / 3,463.168 / 12,963.014205 | 48.354 / 5,642.851 / 5,792.241 / 14,112.545 |
| Fold (`RANGE_FOLD`) | 305.314940; tails 512; bytes 2,305,821,176 | 313.708349 | 289.069 |
| Assembly (`RANGE_FRAG_ASSEMBLE_PHASES`) | 717.756859 (assemble+hash 717.906247+48.215878) | 686.718829 (+51.194) | 674.300942 (+46.804) |
| Group hash/commit/verify | 14.241453 / 0.059516 / 0.000 (8 workers, 16 batches, 2,048 files, 110,208,851,897 B) | 14.879 / 0.060 | 17.470 / 1.078 |
| per-range `RANGE_FRAG_SCAN` walls min/median/max/sum | 527.528 / 1,131.091 / 1,797.832 / 582,662.789 | 597.168 / 1,079.200 / 1,792.484 / 556,696.997 | 277.278 / 487.556 / 892.009 / 257,862.464 |
| per-range `RANGE_FRAG_RANGE` walls min/median/max/sum | 877.242 / 1,518.544 / 2,211.468 / 786,800.285 | 952.694 / 1,551.223 / 2,187.885 / 791,731.296 | 413.121 / 674.444 / 1,075.704 / 353,188.406 |
| GNU faults / FS 512B blocks | minor 2,433,158,066 / major 64,582,438; in 1,305,228,256 / out 2,491,524,456 | minor 3,063,192,447 / major 81,351,444 | minor 5,893,803,932 / major 149,300,884 |
| load1 sampled first/peak/last | 45.23 / **268.09** / 50.75 (shared host) | 67.18 / 441.20 / 54.36 | 7.44 / 148.05 / ~74 |
| free `/mnt/nvme1n1` first/min/last | 7,830,023,524,352 / **7,534,179,610,624** / 7,646,543,732,736 | 8,017,918,854,112 / 7,713,690,988,544 / 7,834,439,704,576 | 8,210,283,380,736 / 7,928,314,458,112 / 8,026,680,778,752 |

Work disk (exact bytes, `work/range-fragment` at end):
- total **114,312,836,871 B** (`du -sm` 109,030 MB): `full`
  44,150,270,927 = chunk `chi` **38,403,890,676** + tails 4,253,784,272 +
  `chi-carry` 744,596,256 + `writer-carry` 747,437,440 + per-range logs
  562,283; `fragments` 66,806,580,693; `wires` 299,545,120; `carries`
  748,864,288; `trailer` 2,305,821,176; `logs` 767,614; `state` 0; root files
  987,053.
- output `out/index` **69,146,841,904 B** (`du -sm` 65,945 MB); retained work
  + output **183,459,678,775 B** (W45 183,459,482,871 B, +195,904 B; W37
  183,461,251,372 B, -1,572,597 B).
- Free `/mnt/nvme1n1` before 7,830,023,512,064 B -> after
  7,646,543,757,312 B (delta -183,479,754,752 B; min sampled
  7,534,179,610,624 B, including live work + shared-host churn). Free
  `/mnt/nvme2n1` before 5,255,848,316,928 -> min 5,180,721,135,616 (74.36 GB
  View scratch) -> after 5,255,830,364,160 B (delta -17.95 MB; W47 wrote
  nothing retained there; read-only references only).

## 7. Plan / job / band / slot / policy differences vs W37 and W45

The W46 wide-lane accounting both recovers slot capacity at width 256 and
removes the fixed frontier/pool bind without explicit controls:
`metrics/compare-w37-w45.tsv` records every compared field.

| field | W37 (64-wide) | W45 (256-wide + controls) | W47 (256-wide + W46 accounting) | note |
|---|---:|---:|---:|---|
| `RANGE_NATIVE_PLAN_CAPACITY` workers / slot prelim / capacity target / target | 64 / 18,243,776 / 13,682,832 / 13,682,832 | 256 / 11,294,720 / 8,471,040 / 8,471,040 | 256 / **22,105,725 / 16,579,293 / 16,579,293** | requested 100,000,000 clamped in all; W47 final slots 22,104,849 |
| `RANGE_NATIVE_POOL` slot_cap / total capacity / arena per lane / marks window per lane | 18,191,360 / 1,164,247,040 / 873,185,280 / 2,310,040 | 11,160,739 / 2,857,149,184 / 535,715,472 / 1,417,248 | **22,104,849 / 5,658,841,344 / 1,061,032,752 / 2,806,992** | W46 charges one Marks/pipe/radix per lane and shares fixed structures across pool=256 |
| plan jobs / bands / ranges / plan bytes / plan sha | 12,372 / 12,372 / 512 / 50,390 / `dfdc4285...` | 20,030 / 20,030 / 512 / 50,723 / `5afee243...` | **10,171 / 10,171 / 512 / 50,180 / `d2c1b61d...`** | -49.2% bands vs W45, -17.8% vs W37; plan differs (slot geometry) |
| route root bands (`bands_in`) / output bands | 1,566 / 12,372 | 2,058 / 20,030 | **1,404 / 10,171** | W46 100 GiB partial observed same 1,404 root bands |
| range row boundaries (`range-plan.txt` R records) | 512 | 512, 51 identical / 461 different vs W37 | 512, **111 identical / 401 different vs W37/M5; 49 identical / 463 different vs W45** | e.g. range 0 W47 rows 208,531,375 vs W37 206,087,647 and W45 200,191,189 |
| directory digest / pages / file bytes / plan_builds / plan_adopts | `e5f76391bf55e84e` / 194 / 64,368,640 / 1 / 128 | `69f07e9432c78fa5` / 313 / 411,541,504 / 1 / 512 | **`667bf1b005d9a256` / 159 / 209,059,840 / 1 / 512** | one immutable plan build; page_bytes 1,314,816 at team 256 |
| directory lookups / page_hits / page_loads / evictions / page_read_bytes | 187,113 / 149,598 / 37,515 / 37,507 / 12,446,576,640 | 301,983 / 233,262 / 68,721 / 68,713 / 90,355,470,336 | **154,098 / 120,213 / 33,885 / 33,877 / 44,552,540,160** | fewer bands/lookups than W45 |
| construction bands_in / bands_out / mode | 1,566 / 12,372 / wave | 2,058 / 20,030 / wave | **1,404 / 10,171 / wave** | same W25 wave path |
| frontier reserved / peak / wave peak | 1,024 / 902 / 902 | 4,096 (explicit) / 1,487 / 1,487 | **6,898 (adaptive) / 737 / 737** | 6,898 = clamp(4*1404+2*513+256); no refusal; peak < default 1024 |
| page cache pages / window credit / work credit | 8 / 2,654,208 / 12,109,056 | 8 / 10,518,528 / 47,956,224 | **6 / 7,888,896 / 48,090,720** | adaptive cache under 8 MiB cap; work credit equals required |
| construction pages_in / pages_frontier / pages_out / file_extent / touched / bounded_floor | 25 / 16 / 194 / 77,971,456 / 77,639,680 / 15,048,144 | 33 / 64 / 313 / 539,078,656 / 486,486,016 / 59,578,320 | **22 / 108 / 159 / 379,985,920 / 253,763,584 / 57,083,184** | -29.5% extent, -57.2% bounded floor vs W45; larger than W37 |
| Route pool / waves / max_wave / splits / jobs / credit peak / extent reserve peak | 64 / 377 / 897 / 3,053 / 195,392 / 152,494,080 / 5,017,807,112 | 256 (explicit) / 447 / 1,483 / 4,953 / 1,267,968 / 726,446,080 / 4,890,799,384 | **256 (team default) / 210 / 730 / 2,315 / 592,640 / 633,221,120 / 4,992,909,080** | no `PFP_ROUTE_POOL` env; `PFP_ROUTE_PARALLEL ... pool=256 fallback=0` |
| lookahead parents / passes / stops / open_windows / max_children | 2,137 / 2,137 / 554 / 2 / 257 | 3,378 / 3,378 / 1,083 / 4 / 257 | **1,653 / 1,653 / 475 / 3 / 257** | same L=128/generations=3/bin_cap=513 |
| Route phases view / route / root_census / root_plan / root_encode / refine / max_depth | 188.396 / 2,436.349 / 28.169 / 0.079 / 400.503 / 2,003.001 / 619 | 202.662 / 4,326.456 / 22.356 / 0.555 / 422.008 / 3,875.031 / 792 | **200.250 / 2,768.614 / 11.749 / 0.582 / 413.015 / 2,335.792 / 555** | Route wall -34.5% vs W45, +13.1% vs W37 |
| Wires runs / order_calls / order_desc / fresh+open | 31,381,597,694 / 12,372 / 84,966,237,833 / 430+81 | 31,381,597,694 / 20,030 / 84,966,237,833 / 408+103 | **31,381,597,694 / 10,171 / 84,966,237,833 / 426+85** | semantic row/run counts identical; internal band split differs |
| Run rows / expand_rows / order_calls / order_desc / wall_s | 1e11 / 1e11 / 12,372 / 84,966,237,833 / 5,792.145 | 1e11 / 1e11 / 20,030 / 84,966,237,833 / 3,462.540 | **1e11 / 1e11 / 10,171 / 84,966,237,833 / 3,461.098** | same as W45 within noise |
| chunk count / chunk bytes / raw count / events | 369,291 / 38,405,519,588 / 24,185,339,204 / 31,381,597,694 | 369,291 / 38,403,295,824 / 24,185,339,204 / 31,381,597,694 | **369,287 / 38,403,890,676 / 24,185,339,204 / 31,381,597,694** | counts/events exact; per-range partition changes bytes +594,852 vs W45 |
| output pin / size / trailer sha / trailer size | `312958d1...` / 69,146,841,904 / `ad23d48b...` / 2,305,821,176 | same / same / same / same | **same / same / same / same** | output pin exact and trailer byte-identical |
| Route wall / Wires wall / Run wall | 2,624.895 / 5,637.515 / 5,792.145 | 4,530.323 / 4,903.645 / 3,462.540 | **2,969.348 / 4,205.450 / 3,461.098** | Route +13.1% vs W37, -34.5% vs W45; Wires -25.4% vs W37; Run -40.2% vs W37 |
| wall / CPU / avg cores / max RSS / PSS peak | 15,393 / 679,426 / 44.14 / 258,916,512 KiB / n/a | 14,310 / 1,408,577 / 98.43 / 352,541,284 KiB / 352,823,415 KiB | **12,145 / 1,368,193 / 112.65 / 445,751,884 KiB / 445,813,416 KiB** | wall -21.1% vs W37, -15.1% vs W45; CPU -2.9% vs W45, +101.4% vs W37; RSS +26.4% vs W45 |

**Relation to W44 and W45**: W44's width-256 attempt reached the team-shrunk
plan geometry (`slots=11,294,720`, `capacity_target=8,471,040`, root bands
2,058) and refused inside paged Route construction after 48 floor lines at
`frontier_credit required=1025 budget=1024 live=1024` (`frontier_reserved=1024`,
`PFP_ROUTE_POOL=64`). W45 completed that width-256 geometry with explicit
`PFP_ROUTE_CONSTRUCTION_FRONTIER=4096` and `PFP_ROUTE_POOL=256` (frontier peak
1,487, Route 4,530 s). W47 completed the same width with **no explicit
controls**, under the private W46 accounting policy: recovered slots
22,104,849 / target 16,579,293, adaptive frontier reserve 6,898 (observed peak
737), adaptive 6-page cache / 7,888,896 B window, team-default pool 256, and
the exact output pin/trailer. The frontier bind is gone (peak 737 vs old
default 1,024); the page/working credits remain bounded and under the 1 GiB/lane
grant. No production default was changed and activation remains NO-GO.

## 8. One-day comparison

One-day Pile (86,400 s for 1.31 TB) implies the same **6,606 s** 100 GB
equivalent budget used by W31/W37/W45.

| evidence | wall (s) | vs 6,606 s budget | linear Pile | input positions/s |
|---|---:|---:|---:|---:|
| W37 full 100 GB combined (64-wide) | 15,394 | 2.3302x | 2.33 days (~56.0 h) | 6.50M |
| W45 full 100 GB wide256 + controls | 14,310 (14,310.974) | 2.1664x | 2.17 days (~52.0 h) | 6.99M |
| **W47 full 100 GB wide256 + W46 accounting** | **12,145** (12,145.520) | **1.8385x** | **1.84 days (~44.1 h)** | **8.23M** |
| W47 Route build | 2,969.348 | 0.4495x | 0.45 days | — |
| W47 Wires | 4,205.450 | 0.6366x | 0.64 days | — |
| W47 Run | 3,461.098 | 0.5240x | 0.52 days | — |
| W47 Wires + Run | 7,666.549 | **1.1605x** | 1.16 days | — |
| W47 assembly + fold + hash | 1,071.437 | 0.1622x | 0.16 days | — |

Honest reading:
- The wide-accounting gate is **21.1% faster wall than W37 (0.7890x)** and
  **15.1% faster than W45 (0.8487x)** while using **2.01x W37 CPU / 0.97x W45
  CPU** and **1.72x W37 / 1.26x W45 max RSS**. It is **still not a one-day
  solution**: full gate 1.84x budget; Wires+Run alone 1.16x budget.
- The W47 win over W45 comes from reduced Route work/geometry (fewer bands,
  lower depth/refine offsets, adaptive frontier/page credits, Route 4,530 ->
  2,969 s, -34.5%), fewer directory/construction pages/lookups, and Wires
  (-14.2%); Run is unchanged (3,462.5 -> 3,461.1 s). Versus W37, Route is
  still 1.13x slower (2,969 vs 2,625 s) and CPU is 2.01x, while Wires (-25.4%)
  and Run (-40.2%) give the wall win under 256 pinned cores.
- Host load was shared: load1 before 51.89, sampled peak 268.09 (external jobs
  plus our 256 threads), after 5.10. Exactness/counters are deterministic and
  independently checked; wall ratios are shared-host observations, not a
  controlled speedup claim.
- **Default activation remains NO-GO**: W47 is a private 5-gate build/runtime
  arm; no production code or defaults were changed. The previous "explicit
  controls prerequisite" is now demonstrated satisfiable by the W46 private
  accounting policy (no env controls), but a default-activation decision still
  needs an approved policy change and re-measurement; one-day remains blocked.

## 9. Verification, reproduce and artifacts

Run from this receipt root:

```
python3 scripts/build_metrics.py \
  --arm /mnt/nvme1n1/erikg/w47/100g-wide256 --outdir metrics
python3 scripts/build_preflight_metrics.py --receipt . --outdir metrics
python3 scripts/compare_w37_w45.py \
  --w37 ../full-100g-combined --w45 ../full-100g-wide256-controls --w47 . \
  --w37-arm /mnt/nvme1n1/erikg/w37/100g-combined \
  --w45-arm /mnt/nvme1n1/erikg/w45/100g-wide256 \
  --w47-arm /mnt/nvme1n1/erikg/w47/100g-wide256 \
  > metrics/compare-w37-w45.tsv
python3 scripts/verify_100g.py \
  --arm /mnt/nvme1n1/erikg/w47/100g-wide256 --receipt . \
  --metrics metrics/metrics.json | tee logs/verification.txt
python3 scripts/verify_receipt.py --receipt . | tee logs/receipt-verification.txt
```

Outputs:

- `logs/verification.txt`: `FULL_100G_WIDE256_ACCOUNTING_GATE_PASS pin=312958d1...
  size=69146841904 rc=0 cmp_rc=0 workers=256 lanes=256
  mode=wide_lane_accounting pool=team256 frontier_source=adaptive
  frontier_reserved=6898 frontier_peak=737 wave_peak=737 cache_pages=6
  window_credit=7888896 work_credit=48090720 prelim_slots=22105725
  final_slots=22104849 jobs=10171 bands=10171 capacity_target=16579293
  plan_sha=d2c1b61d... trailer_sha=ad23d48b... contexts_text_at_zero=512/512
  spool=0 state=0 group_artifacts=0 route_builds=1 route_floor_lines=283
  route_bounded=282 emit_floor_lines=513 grid_checked=512 primary_wires=512
  fallback=0 ownership=1 closed_runs=31381597694 m11_seed=490337464
  scan_expand_rows=0 run_expand_rows=100000000000 row_expansions=1 retained=0
  nonretained=512 ... chunk_selfcheck=512/512 matched_canonical_verify=111/111
  matched_convert_byte_identical=111/111 matched_w45_byte_identical=49/49
  boundary_diff_vs_w37=401/512 boundary_diff_vs_w45=463/512
  global_canonical_cmp=0 wall_s=12145.0 cpu_s=1368192.7 avg_cores=112.65
  maxrss_kib=445751884 pss_peak_kib=445813416
  work_disk_bytes=114312836871 output_bytes=69146841904 budget_ratio=1.8385`.
- `logs/receipt-verification.txt`: `W47_RECEIPT_PASS identity=09011d74+
  bundle759d34eb+bin291bbc7d preflights=ee8d83b1+d61977ca and
  5aa10bac+d049b88a exact wide_lane_adaptive=1690/2182 full=rc0+pin312958d1+
  cmp0+pland2c1b61d+trailerad23d48b full_wide=pool256+frontier_reserved6898+
  frontier_peak737+cache6+window7888896+work48090720
  matched_canonical=111/111 matched_w45=49/49 boundary_diff_vs_w37=401/512
  chunk_selfcheck=512/512 wall=12145s=1.8385x_one_day budget_vs_w37=0.7890x
  budget_vs_w45=0.8487x`.
- Chunk selfcheck/verify tools: `scripts/chi_witness_chunks_test` (SHA-256
  `2431fc88...`, selftest pass), `scripts/chi_chunks_selfcheck.cpp` (compiled
  from it; `logs/verify/chunk-selfcheck.txt/.time.txt`), matched canonical
  verify/convert scripts `logs/verify/verify_one.sh`, `convert_one.sh`; logs
  `chunk-verify-matched.txt`, `chunk-convert-matched.txt`,
  `matched-w37-byte-identical.txt`, `matched-w45-byte-identical.txt`,
  `range-boundary-diff-w37.tsv`, `range-boundary-diff-w45.tsv`,
  `range-boundary-summary-w37.txt`, `range-boundary-summary-w45.txt`
  (also `range-boundary-summary.txt` = W37 copy),
  `chunk-verify-mismatch-sample.txt`.
- Raw arm logs copied into `logs/` (command, samplers, waiter, samples/PSS,
  arm-time/stdout/stderr, rc, UTC/epoch, PID files, stages/assemble/fold,
  journal, groups, range-plan, verification artifacts).
- Identity in `identity/`; metrics/preflight metrics/compare in `metrics/`.

## 10. Files

- `README.md`, `logs/verification.txt`, `logs/receipt-verification.txt`.
- `identity/`: `build-gated.log`, `build-gated.time.txt`, `version.json`,
  `version.txt`, `xsa.sha256`, `MANIFEST-build.sha256`,
  `bundle-verify-gated.txt`, `chi-unit-build.log`,
  `chi-unit-selftest.{stdout,stderr}.log`, `chi_witness_chunks_test.sha256`,
  `git-head.txt`, `git-status-before.txt`.
- `logs/`: full-arm command/samplers/waiter/samples/PSS/time/stdout/stderr/rc,
  PID/UTC files, host free/load/mem/concurrent before/after,
  `stages.stderr`, `assemble.stderr`, `fold.stderr`, `journal.json`,
  `groups.ndjson`, `range-plan.txt`, `contexts.txt`, `chunks.txt`.
- `logs/preflight-100m/`, `logs/preflight-1g/`, `logs/preflight-common/`:
  command, time, stdout/stderr, stages/assemble/fold, journal, range-plan,
  contexts, chunks, key-lines, plan/trailer and index sha, size, UTC, host
  snapshots.
- `logs/verify/`: index/sha/size/cmp/plan-trailer/reference sha,
  verify/convert scripts and matched logs, boundary diff/summary/sample,
  matched W37/W45 byte-identical logs, chunk selfcheck output/time/rc.
- `metrics/`: `metrics.json/.tsv`, `preflights.json/.tsv`,
  `compare-w37-w45.tsv`.
- `scripts/`: `build_metrics.py`, `build_preflight_metrics.py`,
  `compare_w37_w45.py`, `verify_100g.py`, `verify_receipt.py`,
  `verify_bundle.py`, `chi_witness_chunks_test`,
  `chi_chunks_selfcheck.cpp/.sha256`.

## 11. Remaining gaps / blockers

1. **One-day remains blocked**: 12,145 s full gate = 1.8385x the 6,606 s
   budget; Wires+Run alone 7,666.5 s = 1.1605x. Width-256 + W46 accounting is
   wall-faster than W37/W45 but still 2.01x W37 CPU and 1.72x W37 max RSS;
   one-day needs work beyond width/accounting.
2. **Default activation remains NO-GO**: W47 proves the private 5-gate build +
   runtime `PFP_WIDE_LANE_ACCOUNTING=1` completes the wide gate without
   explicit frontier/pool env controls, but no production defaults were changed
   and wide accounting is still gated. The earlier explicit-control
   prerequisite is replaced by a default-activation policy decision + fresh
   default-env gate.
3. **Frontier peak was below the old default**: observed `frontier_peak=737` <
   1024, while `frontier_reserved=6898` provides 9.4x headroom; this run does
   not isolate how much of the W44 refusal fix is the larger target/fewer bands
   versus the adaptive reserve (unlike W45, whose observed peak 1,487 exceeded
   1,024). No frontier/page/work/credit refusal occurred.
4. **Range-partition caveat**: 401/512 range boundaries differ from W37/M5
   (plan jobs/bands 10,171 vs 12,372) and 463/512 from W45. Per-range M5
   raw-chi canonical verify/convert therefore applies exactly to the 111/111
   matched-boundary ranges (byte-identical to W37); all 512 pass standalone
   chunk selfcheck, 49/49 W45-matched chunk files are byte-identical, and
   global canonical parity is proven by exact output `cmp_rc=0` / trailer
   identity. A full per-range M5 raw-chi check would require regenerating raw
   chi under the W47 partition (not done here).
5. **Inherited blockers unchanged**: Pile working disk/repair cap, one-day
   wall, PSS sampling only for the helper (30 s dedicated sampler here; W37 had
   no dedicated PSS series), shared-host load contention (peak 268.1), and
   inherited W37/W44/W45/W46 blockers remain for follow-up lanes.
