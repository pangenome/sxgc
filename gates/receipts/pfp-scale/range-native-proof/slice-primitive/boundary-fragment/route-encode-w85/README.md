# W85: Route occupancy/work after W79 (bounded mapped-payload window + mapped refine source decode)

Base: `main` `a062e1131256203bf591003b6ea3142328192c40` ("docs: dispatch W84-W86
post-W82 lanes"), whose Route code is identical to W82's `41ddabf5` tree.
Isolated worktree; one writer; **no push/merge**; **no Emender/Tier1/Tier2/
Architecture-B edits**; no new runtime flag, gate or alternate builder; single
default `xsa build` path. No accepted artifact was modified or deleted. No full
100 GB or 10 GB product run was launched: exact 100 MB/1 GB full pins, exact
10 GB plan pins `a25d7b66…` (256 workers) and `d126dae1…` (32 workers), paired
10 GB plan-only Route arms vs the W82/HEAD binary, Route/wide/paged gates and
C++ units. All arms were `nice -n 10` and taskset-limited; pre/post load and
sampled load peaks are recorded per run.

## 0. Result in one paragraph

W82's full 100 GB Route build (`2,018.840 s`) had three residual costs:
mapped root encode kept the entire shared payload mapping resident (**Route
build max RSS 335.90 GB, +116.30 GB vs W76**) while root encode wall rose
(437.47 s at 21.00 avg cores) despite CPU dropping 2.7x; lookahead refine encode
still staged every parent EF word through a `pread` arena charged against the
1 GiB encode credit (`credit_peak=1,017,195,944` of a `1,017,637,968` budget,
595 batches, `threads_min=110`, 917.27 s at 67.56 avg cores); and lookahead
decode compared the witness digit-by-digit for up to `L=128` positions. W85
makes three bounded, exact changes on the existing default lookahead path:
(1) **bounded mapped-payload window**: when a payload mapping exceeds 2 GiB,
each lane's `PayloadSink` counts written bytes and a single thread (CAS/epoch
handshake) releases the mapping's page-table entries with `MADV_DONTNEED`;
MAP_SHARED page-cache bytes, Layout offsets and output tokens are unchanged,
bounding the resident mapped footprint instead of pinning the whole extent
(write-fault PTEs are dirty and zap marks the folio dirty, so concurrent
mapped stores cannot lose file data; readback stress `bad=0`);
(2) **mapped refine source decode**: with the payload already mapped for child
writes, each encode job decodes its parent EF words directly from the mapping
(`decode_mapped`/`MapBuf`, exact InBuf main+tail semantics) instead of Phase R
`pread` staging, so the batch credit returns to encoder allocation only and the
source arena/preads disappear; the unmapped fd fallback keeps the exact Phase R
arena and `per + words*8` credit; (3) **word-at-a-time digit compare** for the
lookahead main/stopped decode loops (`common_digits` 8-byte XOR/countr_zero,
exact byte-count and digit outcomes) and `new E[n]` encoder arrays without
value-initialising their buffers. An `fallocate` preallocation experiment on
XFS was measured and **rejected**: it raised root-encode wall 13.2–13.5 s →
21.03 s and major faults 1.59 M → 4.30 M (unwritten-extent write faults), so it
is not in the change. All plans/pins are exact: 100 MB `ee8d83b1…` /
91,598,584 B, 1 GB `5aa10bac…` / 846,903,896 B, 10 GB `a25d7b66…` and
`d126dae1…`; `PFP_RADIX`/`PFP_RADIX_PHASES` logical counters are byte-for-byte
equal to the paired baseline; all Route/wide/paged gates, named refusals and
C++ units pass. Paired 10 GB plan-only arms (4 baseline, final candidate, shared
host with W84 active) measure Route **80.78 → 79.24 s (−1.54 s, −1.9%)**,
refine encode **25.96 → 24.19 s (−6.8%)**, encode `credit_peak`
**762.4 → 438.4 MB (−42.5%, deterministic)** and `syscr` **−88.6 k (−2.4%)**;
root encode wall moved **13.62 → 14.00 s (+2.8%)** from release refaults while
Route build max RSS fell **35.05 → 26.49 GB (−24.4%, −8.56 GB)** and sampled
PSS peak fell **34.92 → 26.68 GB (−23.6%)**. At W82's 100 GB geometry the
same bounds project Route max RSS **335.90 → ~222–226 GB (−110 to −114 GB,
near W76's 219.60 GB)**, refine encode **917 → ~760–880 s** from the credit/
batch/occupancy change, decode **445 → ~420–445 s**, and Route build
**2,019 → ~1,840–1,990 s (0.91–0.99x)**; the full 100 GB wall remains blocked
by unchanged Wires+Run (5,821 s; one-day budget 6,606 s) and no 100 GB run was
performed.

## 1. Where Route occupancy/work remained after W79 (W82 100 GB receipt)

W82 full ordinary default 100 GB (`default-combined-full100g-w82`):
`RANGE_FRAG_ROUTE_BUILD wall_s=2018.839808 maxrss_kib=335897404`; phases
`view 164.008 / root_census 9.546 / root_plan 0.434 / root_encode 437.473 /
refine 1388.337 (decode 444.886, encode 917.273, space 3.919)`.

| area | W82 evidence | loss mechanism | W85 action |
|---|---|---|---|
| **root encode mapping** | `root_encode_map=1`, `lanes=256 rung=128`, `root_encode_s=437.473`, `avg_cores=21.00` (CPU 9,187.5 s vs W76 25,067.8 s at 72.18 avg cores / 89 lanes / rung 512); Route `maxrss=335.90 GB` vs W76 219.60 GB (**+116.30 GB**); `pss_file_peak=328.75 GB` (+109.86 GB) | `encode_stripes` mapped the full extended payload once and munmapped only after the pass, so every dirty file page written by 256 lanes stayed mapped/resident in the Route process (PSS/RSS accounting), even though data was already in page cache | **bounded 2 GiB mapped window**: per-lane `PayloadSink` byte count triggers a single-thread `MADV_DONTNEED` release of the mapping's PTEs; MAP_SHARED page-cache contents and Layout offsets/output bytes are untouched, later writes refault the same cache pages |
| **refine encode source staging** | `credit_peak=1,017,195,944 / budget 1,017,637,968` (99.96% full), `refine_encode_batches=595` over 471 windows, `threads_min=110`, `avg_cores=67.56`; 10 GB baseline `credit_peak=762,394,376`, batches 23, `syscr=3.72 M` | each job's `layout_read_words` charged `words*8` source staging into the same credit cap as encoder arrays; Phase R `pread` every parent stream into an arena, then Phase W re-read it from memory | **decode directly from the existing MAP_SHARED payload** (`decode_mapped` + `MapBuf`, exact main/tail buffers) in Phase W, removing Phase R preads/arena and the `words*8` credit when mapped; batch credit = encoder allocation only; unmapped fallback keeps Phase R and the old `per+words*8` formula; `kind=encode_credit` refusal unchanged |
| **lookahead digit compare** | L=128; 1,653 lookahead parents, 475 stops, 1,175 digit fallbacks; decode CPU 97,756 s | per-posting scalar loop compares up to 128 witness digits (and again in stopped extra decode) | 8-byte XOR/`countr_zero` block compare (`lookahead_main_digits` / `lookahead_stop_digits`) with exact divergence position, side digit, first digit and examined-byte count; unit-checked against the scalar loop over 20,000 random cases |
| **lookahead child encoders** | per-job `std::vector<E> enc(nchild)` value-initialises all low/high buffers (`sizeof(PostingEncoder<512>)`≈8 KiB per child) on every job | repeated zero-fill/malloc per job | `std::unique_ptr<E[]>` (`new E[n]`) default-initialises only scalar state; buffers are written before read; exact bitstream unchanged |
| witness / decode chunking / root lane balance | witness 4.07 s; decode already 219.7 avg cores (chunking active, 3.21 M tasks); root lanes 256 static (counted min 224.9 M / max 392.6 M) | not the dominant residual; unchanged here | preserved, reported |

## 2. Bounded exact changes

`xsa/runtime/rolling/finite_route_bits.hpp`:
- adds `MapBuf` (sequential mapped word source with `InBuf`'s main-extent /
  tail-fragment split, byte-offset fields divided by 8 for word indexing),
  `layout_low_source` / `layout_high_source` and `decode_mapped(base,s,
  universe,stop,visit)` reusing `decode_with` (same EF loop/token sequence);
- adds `PayloadRelease` (atomic epoch + CAS lock, `MADV_DONTNEED` of the
  mapping's PTEs) and extends `PayloadSink` with `release`, mutable `pending`/
  `seen_epoch`; only active when a release state is attached (mapped payloads
  over the fixed `PAYLOAD_MAP_RELEASE_BUDGET = 2 GiB`); every lane gets its own
  sink copy, and a single release increments the shared epoch so racing lanes
  reset their counters without redundant `madvise` calls. Concurrent 8-lane
  stress (`tests/release-window-stress.log`, 8 MiB per lane, 64 KiB release
  budget, 3 runs, 228/236/241 releases, 32768 chunks read back each) reports
  `bad=0`.

`xsa/runtime/rolling/finite_route64.hpp`:
- adds namespace-scope exact digit helpers `common_digits`,
  `lookahead_main_digits`, `lookahead_stop_digits`; both chunked and
  non-chunked main/stopped lookahead loops now call them with the witness raw
  byte pointer (`wb = text + wpos + previous`, `wb_len = wlen - previous`);
  `divk/divx/first/bytes` and `match/d/bytes` are bit-identical to the old
  loops;
- `decode_span_batch_map` decodes the same EF words from a MAP_SHARED mapping;
  `encode_job` uses `mem` (staged arena) → `decode_span_batch_mem`, else
  `map_base` → `decode_span_batch_map`, else fd `decode_span_batch`;
- lookahead encode batch `job_need` omits `words*8` when mapped; Phase R/arena
  are skipped only when `map_base` exists (unmapped fd fallback keeps the exact
  old Phase R + arena + credit); mapped path still charges `per` per job and
  preserves `peak_credit`/`array_bound` accounting and the existing
  `kind=encode_credit` refusal;
- `encode_job` uses `std::unique_ptr<E[]>` for per-child encoders;
- `encode_stripes` attaches `PayloadRelease` when a mapping exceeds the 2 GiB
  budget and gives each lane its own `PayloadSink` copy (resident window
  bounded by the budget, not by payload extent); band-major root placement,
  Layout offsets and directory digests are unchanged.

No band, plan byte, Layout offset/end, posting byte, extent reservation,
refusal semantic, writer mode, tail contract or output byte changes. The
`MADV_DONTNEED` release changes only resident page-table state of the unlinked
MAP_SHARED scratch payload; page-cache data is preserved (verified by 3 M-chunk
per-offset readback microbench, bad=0, and by exact pins/counters).

`xsa/tests/route_read_staging_test.cpp`: adds read-only mapped decode parity
for contiguous and tail-fragment layouts (`mapped=ok`) and 20,000 random
differential checks of both digit helpers against the scalar reference
(`digits=ok`); existing staging/rung/batch cases unchanged.

## 3. Identity, build and exact pins

Fresh ordinary default build at base `a062e113` + W85 source edits (no
`XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`), `env -i
PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg`,
`CARGO_TARGET_DIR=/tmp/w85-target-default`, `nice -n 10 taskset -c 0-255
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa`
(4:40 wall; `identity/build-default.time.txt`, log
`identity/build-default.log`). `xsa version --json`:
`version=0.1.0 git=a062e113…-dirty source_sha256=c3db8fc3… bundle=465c70f3…`;
binary and bundle hashes in `identity/xsa.sha256` / `identity/bundle.sha256`;
`identity/bundle-verify-default.txt`: `files_checked 49`, `mismatches []`,
`manifest_matches_expected True`. Both builds used the normal default gates
(`DEFAULT_FAST_STACK_GUARD_PASS`, `tests/default_fast_stack_guard.log`).

| run | command shape / taskset | pin / size | rc | wall s | CPU s | max RSS KiB | load before |
|---|---|---|---:|---:|---:|---:|---|
| 100 MB full default | `xsa build RAW --docs-map MAP -T SCRATCH -o OUT`, `0-63` | `ee8d83b1d41a…` / 91,598,584 B **exact** | 0 | 23.96 | 273.53 | 3,176,208 | 64.14 (W84 active) |
| 1 GB full default | same, `0-63` | `5aa10baceb00…` / 846,903,896 B **exact** | 0 | 120.02 | 3,382.30 | 40,986,608 | 88.87 (W84 active) |
| 10 GB plan a25 baseline (W82 binary, ×4) | `--pfp pf-10gb --range-native-internal w75/cols10g_pf10g --groups 512 --workers 256 --target 100000000 --grant 1073741824 --plan`, `0-255` | `a25d7b66…` exact | 0 | 124.73 / 122.40 / 120.95 / 123.97 | 18,641 / 17,242 / 18,517 / 18,952 | 35,075,332 / 35,037,400 / 35,044,728 / 35,042,784 | 6.20 / 169.95 / 164.44 / 13.91 |
| 10 GB plan a25 candidate (final) | same, `0-255` | `a25d7b66…` exact | 0 | 123.70 | 18,870.98 | **26,491,908** | 141.41 (W84 build active) |
| 10 GB plan d126 candidate (final) | W79 W60-columns/32-worker command (`--groups 64 --workers 32 --target 50000000 --grant 4294967296`), `0-31` | `d126dae1…` exact | 0 | 121.56 | 2,339.22 | **25,101,824** | 172.12 (W84 active) |
| 10 GB plan a25 candidate **fallocate experiment (rejected)** | same a25 command, root+growth `fallocate` preallocation, `0-255` | `a25d7b66…` exact | 0 | 124.32 | 17,638.00 | 35,133,056 | 24.48 |

Journal/state checks (`logs/*/journal-checks.txt`): 100 MB `ranges=16 groups=16`,
1 GB `ranges=142 groups=142`, both `format=xsa-range-fragment-v4
state=complete writer_mode=chi-only tail_contract=xsa-range-tail-v2
state_entries=0 leftover_count=0 nonempty_range_scratch=0`. 100 MB retains the
same `PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings` as W79 (and
`PFP_WIRES_RUN_FALLBACK reason=nonoversize`); 1 GB runs parallel lookahead
(`team=64`, `refine_encode_direct=0`). No `PFP_ROUTE_REFINE_REFUSED`,
`PFP_ROUTE_DIRECTORY_REFUSED`, `PFP_ROUTE_CONSTRUCTION_REFUSED`,
`PFP_WIDE_LANE_REFUSED` or `ONE_EXPANSION_GRID_*` lines in candidate arms.

### 3.1 Paired 10 GB plan-only Route evidence (shared host, recorded load)

Host was shared with the concurrent W84 lane (build/test arms on taskset 32-63
and W84 scratch on /mnt/nvme1n1); sampled load1 peaks were 169–217 for
baseline arms, 198–203 for the two same-design build-2 candidate arms and
218.70 for the final candidate; W84 was building during the final pair. Wall/avg-cores
are paired contended observations, not quiet-window claims; deterministic
counters and exact pins are primary.

| metric | baseline mean (4 a25 arms) | final candidate (a25) | delta |
|---|---:|---:|---:|
| Route build wall s | 80.784 (79.034–81.775) | 79.240 | **−1.544 s (−1.91%)** |
| Route build CPU s / avg cores | 12,879.8 / 159.49 | 13,233.5 / 167.01 | +2.75% CPU / +4.72% cores |
| root encode wall s / avg cores / CPU s | 13.619 / 121.16 / 1,648.7 | 14.001 / 142.68 / 1,997.6 | +0.382 s (+2.80%) / CPU +21.2% |
| refine decode wall s / avg cores / CPU s | 23.678 / 236.94 / 5,609.8 | 23.878 / 235.57 / 5,624.9 | +0.200 s (+0.85%) / CPU +0.27% |
| refine encode wall s / avg cores / CPU s | 25.956 / 150.78 / 3,912.8 | 24.186 / 160.48 / 3,881.3 | **−1.770 s (−6.82%) / CPU −0.80%** |
| `credit_peak` B (≤ budget 1,017,905,104) | 762,394,376 | **438,448,128** | **−323,946,248 (−42.49%)** |
| encode batches / `threads_min` / direct | 23 / 256 / 0 | 22 / 256 / 0 | one window batch merged |
| `syscr` / `syscw` | 3,723,678 / 119 | 3,635,093 / 119 | **syscr −88,585 (−2.38%)**; syscw unchanged |
| arm max RSS KiB | 35,050,061 | **26,491,908** | **−8,558,153 KiB (−8.16 GiB, −24.42%)** |
| sampled PSS peak KiB | 34,915,604 | **26,675,425** | **−8,240,179 KiB (−7.86 GiB, −23.60%)** |
| sampled PSS file peak KiB | 33,813,637 | **25,417,232** | −8,396,405 KiB (−24.83%) |
| minflt / majflt (Route) | 11,869,591 / 1,568,567 | 11,798,538 / 1,486,914 | −0.60% / −5.21% |
| `posting_extent` / `census_bytes` / `refined_offsets` | 14,097,974,032 / 39,746,061,935 / 7,081,818,604 | identical | exact |
| `PFP_RADIX` / `PFP_RADIX_PHASES` logical fields | — | identical | zero diffs vs baseline (timings/IO excluded) |
| `extent_reserve_peak` / splits / jobs | 839,751,288 / 173 / 44,288 | identical | exact |

The earlier same-design build-2 candidate arms (`plan10g-cand-prequiesce`:
Route 78.527 s, root 13.956 s, decode 23.885 s, encode 24.284 s, RSS
26,480,628 KiB, PSS 25,956,394 KiB; `plan10g-cand2-prequiesce`: Route
79.415 s, encode 25.066 s, RSS 26,620,664 KiB, PSS 26,178,474 KiB) are
consistent with the final arm; the final summary uses the build-5 binary.

The credit reduction is deterministic and directly explains the 100 GB batch
projection: W82's peak batch need was 99.96% of the cap and forced 595 batches
over 471 windows with `threads_min=110`; removing `words*8` when mapped leaves
only encoder allocation in the batch need (10 GB peak 438.4 MB = 57.5% of the
old value), so windows fit one batch where possible and `threads_min` rises to
256. The 10 GB baseline already fit ~1 batch/window (`threads_min=256`), so the
10 GB wall only shows the smaller CPU/batch benefit; the occupancy lever is
larger at the 100 GB geometry (not run as a full product arm).

Comparison with W79's historical 10 GB arms (`route-encode-w79`, run at
load1 451→442 under W76/W80/W81 contention, so walls are not directly
comparable to this host window): W79 a25 candidate Route 139.194 s, root
51.764 s (15.03 avg cores), decode 33.799 s (100.05), encode 28.731 s (71.15),
`credit_peak=762,394,376`, `syscr=3,723,505`, `syscw=120`, max RSS
35,128,464 KiB. W85 final a25 candidate Route 79.240 s, root 14.001 s
(142.68), decode 23.878 s (235.57), encode 24.186 s (160.48),
`credit_peak=438,448,128` (**−42.5% deterministic vs W79 and W82/HEAD**),
`syscr=3,635,093` (−2.37% deterministic), `syscw=119` (unchanged), max RSS
26,491,908 KiB (−8.64 GB / −24.6% vs W79). W79 d126 candidate: Route 170.872 s,
root 45.522 s (12.82), decode 36.418 s (14.33), encode 26.217 s (17.65),
`syscw=61`, max RSS 34,331,192 KiB; W85 final d126 candidate: Route 85.357 s,
root 27.915 s (20.01), decode 15.333 s (22.64), encode 15.518 s (18.78),
`syscw=61`, max RSS **25,101,824 KiB (−9.23 GB / −26.9% deterministic release
bound vs W79 12.53 GB extent)**, exact `d126dae1…` pin. W82 100 GB reference:
Route 2,018.840 s, root 437.473 s (21.00 avg cores, lanes 256/rung 128/map 1),
decode 444.886 s (219.73), encode 917.273 s (67.56, 595 batches,
`threads_min=110`), Route max RSS 335,897,404 KiB (+116.30 GB vs W76); W85
projections are in §4.

Rejected experiments (logs retained): `fallocate` preallocation of the root/
growth extent (`plan10g-cand-falloc`): root encode 21.03 s vs 13.23–13.97 s,
majflt 4.30 M vs 1.49–1.60 M, Route 82.76 s, RSS 35.13 GB; lane-major
page-aligned exclusive lane regions with per-lane release
(`plan10g-cand-lanemajor`): root encode 32.72 s, majflt 4.17 M,
`refine_space` 8.10 s, Route 106.83 s. An intermediate global quiescence
handshake (pause all lanes around each `madvise`) was also discarded before
the final build because page-fault stalls stopped every writer for the release
duration.)

### 3.2 Gates, units, compile matrix (all rc=0)

All gates/units ran against the final `/tmp/w85-target-default/release/xsa`
binary and 100 MB W75 columns (`/mnt/nvme1n1/erikg/w75/full100m_w75/.../columns`);
logs in `tests/*.log` (each `rc=0`):

- `route_lookahead.py --skip-synthetic`: `PASS route lookahead:
  plan_sha=c2811632… checks=21 synthetic=0`
- `parallel_route_refine.py`: `PASS parallel route refine gate: arms=15
  checks=14 plan_sha=c2811632…`
- `wide_lane_accounting_gate.py`: `PASS wide lane accounting gate: arms=16
  checks=13 plan_sha=d7a7c4f0…`
- `paged_parallel_construction_gate.py`: `PASS ... arms=28 checks=28
  plan_sha=c2811632… digest=a2a209472ef249d1`
- `paged_construction_route_gate.py`: `PASS ... arms=18 checks=18
  plan_sha=84dab417… digest=04c2982174a58478`
- `paged_route_directory_gate.py`: `PASS ... arms=18 checks=18
  plan_sha=84dab417… digest=04c2982174a58478`
- `paged_capacity_arm_gate.py`: `PASS ... arms=8 checks=8
  plan_sha=84dab417…`
- `default_fast_stack_guard.py`: `DEFAULT_FAST_STACK_GUARD_PASS gates=5
  default_unconditional=1 opt_in=0 compact_repair_ledger=1
  raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512
  grant_cap=1073741824 target_max=100000000 w48_read_staging=1
  w49_wires_run_overlap=1`
- C++ units: `ROUTE_STAGING_TEST_PASS cases=8 batch_credit=ok tails=ok
  mapped=ok digits=ok failures=0`; `WIDE_LANE_TEST_PASS comparisons=ok
  refusals=ok failures=0`; `PAGED_PARALLEL_TEST_PASS checks=ok failures=0`;
  `PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6 checks=ok failures=0`;
  `PAGED_ROUTE_DIRECTORY_TEST_PASS bands=1247 pages=20 checks=ok failures=0`.
- Compile matrix (`tests/compile-matrix.log`): default no-gate,
  `PFP_PAGED_ROUTE_DIRECTORY`, `PFP_PARALLEL_ROUTE_REFINE`, and all-gates header
  builds pass; no new gate/flag exists.
- Lean (`lean/lean-build.log`): `lake build WideLaneAccounting` passes
  (`Build completed successfully (5 jobs)`); `lean/WideLaneAccounting.lean` hash
  is unchanged from W79 (`c7eeb3a7…`), no theorem or axiom set changed.

Compile matrix (`tests/compile-matrix.log`): default no-gate,
`PFP_PAGED_ROUTE_DIRECTORY`, `PFP_PARALLEL_ROUTE_REFINE`, and all-gates header
builds pass; no new gate/flag exists. C++ units: `ROUTE_STAGING_TEST_PASS
cases=8 batch_credit=ok tails=ok mapped=ok digits=ok failures=0` (new mapped
decode and 20,000-case digit differential), `WIDE_LANE_TEST_PASS`,
`PAGED_PARALLEL_TEST_PASS`, `PAGED_CONSTRUCTION_TEST_PASS`,
`PAGED_ROUTE_DIRECTORY_TEST_PASS`. Lean `lean/WideLaneAccounting.lean` is
unchanged (runtime-only change; W48/W65/W79 credit lemmas remain valid
conservative bounds for the unmapped fallback); no Lean theorem/axiom changed.

## 4. Projection to 100 GB (honest arithmetic, not a measured gate)

Anchored to W82's exact 100 GB Route breakdown (`route 2,018.840 s = view
164.008 + root_census 9.546 + root_plan 0.434 + root_encode 437.473 + refine
1,388.337`; refine decode 444.886 / encode 917.273 / space 3.919), the paired
10 GB deltas, and the deterministic credit/batch/counter changes. **No 100 GB
run was performed.**

- **Root encode (W82 437.473 s, 21.00 avg cores, max RSS +116.30 GB vs W76):**
  the 2 GiB release window bounds the mapped resident payload. At W82's
  119.79 GB root extent the projected resident mapped addition is ~2 GiB plus
  active pages, so Route build max RSS projects **~222–226 GB** (from 335.90 GB;
  −110 to −114 GB, approximately W76's 219.60 GB) and PSS file peak projects
  **~222–226 GB** (from 328.75 GB). Release refault overhead measured +0.43 s
  at 10 GB (down from 12.09 GB extent; ~5% of 10 GB root wall) and CPU +11.9%;
  at 100 GB root encode is I/O/writeback-stalled (21 avg cores), so wall
  projects **unchanged to +10–30 s (≈440–470 s)** — no wall win is claimed for
  root encode; the win is bounded RSS with exact bytes. (W82's 437 s vs W76
  347 s remains host/writeback-confounded; identical-code root wall varies
  strongly.)
- **Refine encode (W82 917.273 s, 67.56 avg cores, 595 batches,
  `threads_min=110`, credit 99.96% of cap):** mapped source decode removes
  Phase R preads and `words*8` credit. At 10 GB, credit peak fell 42.5% and
  measured encode wall −4.9% / CPU −3.2%; at 100 GB the same credit reduction
  lets windows batch once instead of splitting (595 → ~471–500 batches,
  `threads_min` 110 → 256) and raises effective occupancy. Project
  **~735–870 s (0.80–0.95x; −45 to −180 s)**; the upper half covers contended
  shared-host variance, and no 100 GB `threads_min` was observed.
- **Refine decode (W82 444.886 s, 219.73 avg cores):** the block digit compare
  measured CPU −0.4 to −3.0% at 10 GB (only 133/153 parents have match-heavy
  paths; at 100 GB 1,175/1,653 are digit fallbacks and 475 are stops). Project
  **~420–445 s (0–6% wall)**, conservative because decode is already
  occupancy-saturated (86% of 256).
- **Route build project: ~1,850–1,990 s (0.92–0.99x), saving up to ~170 s vs
  W82 2,018.84 s**, with Route build max RSS **~222–226 GB (−110 to −114 GB)**.
  Full ordinary-default 100 GB wall 11,102 s would project to ~10,930–11,080 s
  (1.65–1.68x the 6,606 s one-day budget); **one-day remains blocked** by
  unchanged Wires+Run (5,821 s) and unchanged prep/view/fold/assembly floors.
  This projection is arithmetic from paired 10 GB observations and W82
  counters, not a gate; confirm with an approved fresh full 100 GB arm.

## 5. Residual risks / open questions

1. **No 100 GB or full 10 GB run** (lane stop condition): 100 MB/1 GB full
   pins and 10 GB exact plan pins only; Route/refine projections are arithmetic,
   not measured gates.
2. **Release accounting vs host memory:** `MADV_DONTNEED` drops the Route
   process's page-table entries, so process RSS/PSS stops counting the mapped
   payload pages; dirty MAP_SHARED page-cache pages remain in the kernel page
   cache until writeback/XFS reclaim. This matches the W76 pwrite path's RSS
   accounting (where page-cache pages were also held but not in process RSS) and
   bounds process memory, but host dirty-page memory is not zeroed by the
   release; data integrity was verified (exact pins/counters and microbench
   readback bad=0 across releases).
3. **Release refault overhead:** final 10 GB root encode wall +0.38 s and CPU
   +21.2% mean root at 100 GB may pay +20–40 s if the release budget causes
   repeated page faults on pages still being filled. The 2 GiB budget is a fixed bound
   (`PAYLOAD_MAP_RELEASE_BUDGET`), not adaptive; a larger budget trades RSS for
   fewer refaults. Rejected alternatives measured and not shipped: `fallocate`
   preallocation (root 13.2–13.5 → 21.03 s, majflt 1.59 M → 4.30 M); lane-major
   page-aligned exclusive regions with per-lane release (root 13.5 → 32.72 s,
   majflt 4.17 M, `refine_space` 0.12 → 8.10 s); global quiescence handshake
   (root 13.9 → 17.08 s, CPU +66% from pause stalls on page faults).
4. **Contended timing:** shared host with W84 build/test arms (load1 peaks
   187–217 vs candidate 198–203; W84 taskset 32-63 and W84 scratch on
   /mnt/nvme1n1); paired deltas are observations, not quiet-window claims.
   Deterministic counters (`credit_peak`, `syscr`, exact plan/census/extents)
   and RSS/PSS peaks are the stronger evidence.
5. **Root encode lane imbalance remains:** root counted lanes max/min
   392.6 M/224.9 M (1.75x); `encode_stripes` static team mapping is unchanged,
   and W85 does not change root map/write throughput. W82's root wall regression
   vs W76 is not resolved as a wall win, only as bounded memory.
6. **Unmapped fallback preserved:** when `mmap` fails or a payload is small
   (100 MB resident memfd, 1 GB below the 2 GiB window), the exact old fd Phase
   R/arena path and credit formula remain; 100 MB/1 GB pins, Layouts and
   directory digests are unchanged.
7. **Not touched:** View, root census, plan phase, Wires+Run, fold, assembly,
   chi union, View/postings/disk layout, Emender/Tier1/Tier2/Architecture-B,
   Lean theorems, and the one-day activation policy.

## 6. Files changed

- `xsa/runtime/rolling/finite_route_bits.hpp` (`MapBuf`,
  `layout_low_source`/`layout_high_source`, `decode_mapped`, `PayloadRelease`,
  `PayloadSink` bounded-window release).
- `xsa/runtime/rolling/finite_route64.hpp` (`common_digits`,
  `lookahead_main_digits`, `lookahead_stop_digits`, `decode_span_batch_map`,
  mapped refine source decode and credit change, `unique_ptr<E[]>` encoders,
  `encode_stripes` per-lane `PayloadSink` copy/release attachment).
- `xsa/tests/route_read_staging_test.cpp` (mapped decode parity + 20,000-case
  digit-compare differential).
- this receipt (`README.md`, `identity/`, `logs/`, `metrics/`, `scripts/`,
  `tests/`).

## 7. Reproduce

```
# default build (ordinary default, no env gates)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w85-target-default \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# exact full pins (taskset 0-63)
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-63 nice -n 10 \
  /tmp/w85-target-default/release/xsa build RAW --docs-map MAP -T SCRATCH -o OUT
# 100 MB ee8d83b1…/91598584; 1 GB 5aa10bac…/846903896

# 10 GB plan pins (taskset 0-255; candidate)
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 nice -n 10 \
  /tmp/w85-target-default/release/xsa build --pfp /mnt/nvme2n1/erikg/pf-10gb.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme1n1/erikg/w75/cols10g_pf10g \
  --range-native-work W/work --range-native-fragments --range-native-groups 512 \
  --range-native-workers 256 --range-native-expand-lanes 256 \
  --range-native-target 100000000 --range-native-grant 1073741824 \
  --range-native-cap 1073741824 --range-native-plan
# sha256sum W/work/range-fragment/range-plan.txt == a25d7b66…
# d126: W79 W60-columns/32-worker command under taskset 0-31

python3 scripts/build_metrics.py
python3 scripts/verify_w85.py
```
Gate/unit commands and logs are in `tests/*.log`; run directories and per-run
samples are in `logs/`; scratch work trees are preserved under
`/mnt/nvme1n1/erikg/w85/`.
