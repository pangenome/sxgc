# W111 — Route refine decode/encode work and occupancy (ordinary default byte path)

Base: `main` `609e3a8fd8075c804ce2a50c3d11536beee934ec` ("receipt: W110 merged-main
pins exact; update roadmap and start Route refine lane"). Isolated worktree; one
writer; **no push/merge**. Scope: ordinary default byte `xsa build` Route/refine
only; no token/XSTK2/A10/A10-plan edits, no hidden flags/env opt-ins or alternate
product paths, no guard evasion, no 100 GB run, no Pile/serving/scale work.
Every build and arm ran under `env -i` with no `XSA_BUILD_*`, `PFP_*` or
`ONE_EXPANSION_*` variables; every ordinary-default arm was the unflagged
command `xsa build RAW --docs-map MAP -T SCRATCH -o OUT`. All changes are
unconditional default-path work; exact pins, plans, ranges, trailers, columns
and per-range artifacts are preserved and every credit/geometry counter is
unchanged.

## 0. Result in one paragraph

A temporary uncommitted profile of the ordinary-default Route-only arms at
1 GB and 10 GB (same `plan-native` shape and plan bytes as the default
range-fragment session; W109 100 GB ledger in view) found four residual Route
costs inside the current credits: (1) **per-pass/per-parent lookahead scratch
churn** — every chunked decode pass constructed and destroyed
`tasks × sizeof(LookLaneState)` (14,352 B/task; 16.5 MB/pass at 256 lanes,
225,236 tasks over 2,790 chunked passes and 1,653 lookahead parents at 100 GB
≈ 52 GB of fresh mapping/page-fault/munmap, measured 6.1 ms serial per 721-task
pass at 1 GB ≈ 17% of the pass); (2) **`resolve_spans` page-walk**: monotone
stripe tokens usually advance exactly one page and an extra page continues the
previous rank, but every non-same-page token ran the anchor popcount walk of
`pages.locate`; (3) **the stopped-window extra decode** (23 passes / 1.70e9
postings / 2.4–2.9 s at 10 GB) cannot be removed without per-lane divergence
histograms or per-posting tags that do not fit the current lookahead credit
(`credit=262144` arm leaves 2,032 B/lane); and (4) **the second encode resolve
pass and the mapped-sink window teardown** — a per-window 2 B routing side
array measures 1.12 GB for the largest 10 GB window, above the 1,017,905,104 B
credit budget minimum, and per-window `munmap` costs 1.8–2.6 s serial = 12–18%
of refine encode wall. W111 implements the two bounded exact changes that stay
inside current credits/geometry: **reusable lookahead scratch pools with
in-place per-task/per-lane reset inside the existing decode pass loops**
(no new parallel regions or barriers — a parallel witness-sampling experiment
was measured 4× slower and reverted; region/barrier cost dominates under
shared-host load) and the **dense next-page fast path** in `resolve_spans`, plus
a stripe-shifted unit case. Measured on paired Route-only arms (load recorded
per arm): at **1 GB, 40-CPU pinned pairs** refine decode wall **0.421 → 0.385 s
(0.914×, −8.6%)**, decode CPU **0.943× (−5.7%)**, refine **0.919 → 0.867 s
(−5.6%)**, arm CPU **−2.9%**; at **10 GB, 256-CPU alternating pairs** (shared
host load 58–220) refine decode CPU **3,640.8 → 3,431.4 s (0.943×, −5.8%)**,
refine encode CPU **2,482.8 → 2,301.1 s (0.927×, −7.3%)**, refine CPU
**−6.4%**, arm CPU **−2.5%**; refine wall ratios are 0.990×/0.982× (walls are
noise-limited while host load was 180–220; root encode, whose code is
unchanged, varied +6.0% wall in the same pairs). All exact gates are green:
100 MB `ee8d83b1…`/91,598,584 B, 1 GB `5aa10bac…`/846,903,896 B, 10 GB
`5f133df3…`/7,780,454,408 B with external `cmp_rc=0` on every arm; plans
`84dab417…`/`2cafff0f…`/`a25d7b66…`, ranges, trailers, all five columns and
all per-range `chi`/`tail`/`fragment` bytes identical base vs candidate
(16/16, 142/142, 512/512); credit/geometry counters identical
(`credit_peak=438,448,128`, `windows=22`, `splits=173`, `jobs=44,288`,
`batches=22`, `decode_chunk_tasks=225,236` at 10 GB; 1 GB pinned identical);
all Route/wide/paged gates, named refusals and C++ units pass; cargo test is
`145 passed; 5 failed; 2 ignored` — the same five pre-existing baseline
failures as merged main. Honest 100 GB projection (no 100 GB run): refine
decode ~0.94× and encode CPU ~0.93×, Route build ~**1,700–1,760 s
(0.926–0.958×, saving ~75–135 s)**, ordinary default full 100 GB ~**7,700–7,750 s**
against the 6,606 s one-day budget (**gap ~1,090–1,150 s**). The measured
10–20% Route target is **not** reached inside current credits: the stopping
items are the per-window routing side array and the stop-pass divergence
histogram, both sized below with explicit bounded-credit proposals (§6), not
silently allocated. One-day is **not** claimed.

## 1. Profiles: where ordinary-default Route refine work is

Temporary uncommitted instrumentation (not in the diff, binary not shipped):
per-pass/per-task timers around `make_decode_plan`, the per-pass `tls`
construction, the parallel region, `decode_chunk_batch`/`resolve_spans`/digit
compare/histogram callbacks, encode per-job alloc/body/finish, `mmap`/`munmap`,
and per-window batch wall/sum/max/effective-parallelism. Raw logs:
`logs/profile/instrumented-*.log`; summary `logs/profile/profile-breakdown.txt`.

### 1.1 10 GB Route-only default geometry (workers=256, ranges=512, target=100M, grant=cap 1 GiB)

`PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256 credit_budget_min=1,017,905,104
credit_peak=438,448,128 waves=3 max_wave=128 window=8 windows=22 max_window=8
extent_reserve_peak=839,751,288 splits=173 jobs=44,288`
`PFP_ROUTE_LOOKAHEAD L=128 G=3 bin_cap=513 parents=153 passes=153 stops=23
gen_fallbacks=0 digit_fallbacks=130 extra_decodes=23 max_children=171 look_bytes=3,682,304`

| component | wall / CPU | counters (10 GB) |
|---|---:|---|
| decode main pass | 13.16–17.84 s | 153 passes, 6,452,992,617 postings, 175,803 tasks |
| decode stop pass (extra decode) | 2.40–2.87 s (prof10g4 4.85 s at load 206) | 23 passes, 1,695,512,809 postings, 26,469 tasks |
| classify (mode-0/range) | 1.39–1.84 s | 20 chunked passes + 130 non-chunked, 628,825,987 postings |
| witness sample | 0.35–0.48 s serial | 153 parents × ≤256 lanes, `first_posting_rel` + `v.span` + 64-byte hash |
| encode batches | 12.2–13.4 s batch wall; 2,671–3,666 CPU-s | 22 batches = windows, 44,288 jobs, `threads_min=256` |
| encode mapped-window teardown | `mmap` 0.0008 s; **`munmap` 1.78–2.62 s serial** | 22 windows; 12–18% of `refine_encode_wall` 14.77–17.96 s |
| refine encode total | 14.5–18.0 s wall; 1,841–2,608 CPU-s; 116–181 avg cores of 256 | |

Batching/straggler structure: jobs are one per `(split, lane)` sorted by source
posting count descending; every window fits one credit batch at this geometry
(`encode_batches == windows == 22`). 21 of 22 batches have in-region efficiency
**0.898–0.975** (avg cores during batches 219–224). Window 0 is dominated by
one split: `win=0 li=1 posts=194,626,305 rows=227,262,853 mode=2 nchild=171
leff=128 kstop=84 lanes_nonempty=256 srcmax=15,394,081 top8=48,585,014`
(20.8× the lane mean). Its single heaviest `(split, lane)` job takes
**1.90–2.10 s = the whole window-0 batch wall** (eff 0.538–0.577, `maxjob`
equals `wall`); per-split `srcmax/lane-mean` averages 6.18× (max 20.79×).
Encoder per-job phases: `body` 2,610–3,639 CPU-s (resolve ~54–56%, route
~16–22%, mapped `put_sink` ~22–23%, EF decode ~6% of body by phase counters,
matching W107's probe attribution), `alloc` 3.0–4.9 CPU-s, `finish` 19–58
CPU-s. `munmap` is proportional to touched PTEs (confirmed by a microbench:
400 MB touched → 48 ms, 2,048 pages → 1.1 ms, untouched → 0.0 ms), so the
per-window teardown is a fixed serial cost of the W85 bounded mapping window,
not a mapping-size artifact.

Repeated lookups: W107's `SpanMemo` already removes same-page/same-rank
repeats (22.3% same rank, ~11% same page). What remains per distinct rank is
two dependent random loads in `v.spans` (`parse` id column ≈1.6 GB and
`vocab.offsets` ≈1.65 GB at 10 GB; ~190 GB at 100 GB) plus the anchor walk of
`pages.locate` and one `after_heads` bitmap read; decode self-time is 60–70%
resolve, 31–34% digit compare, ~6% histogram.

Stop-pass leverage: of the 23 stop parents (1,695,512,809 postings), kstop
distribution is **kstop=1: 15 splits/765,901,056 postings; kstop=2: 4/417,463,586;
kstop=3: 2/284,169,403; kstop=19: 1/33,352,459; kstop=84: 1/194,626,305** —
**86.6%** of stop postings have `kstop ≤ 3`.

### 1.2 1 GB Route-only default geometry (workers=160, ranges=142, target=10,000,006)

11 parents, 2 windows, 2 encode batches, 1,760 jobs, 160 lanes. Main decode
pass wall 0.034–0.038 s with **`std::vector<LookLaneState> tls(721)` construction
= 6.1 ms serial (~17% of the pass)**; bounds loop + region entry ~5.6 ms
(includes thread wake-up); in-region task efficiency 0.86–0.92. Encode window
0 wall 0.266 s with `maxjob=0.263 s` (srcmax 2,239,581 = 6.2× lane mean),
window 1 0.077 s (eff 0.885/0.916).

### 1.3 100 GB ledger (W109, external; for scale of the same structure)

`RANGE_FRAG_ROUTE_BUILD wall_s=1836.175 cpu_s=254,994.6 maxrss_kib=228,045,520`;
`refine_decode_s=548.480 (126,328 CPU-s, 230.3 avg cores)`;
`refine_encode_s=826.161 (78,705 CPU-s, 95.3 avg cores)`;
`root_encode_s=243.680 (25,419 CPU-s, 104.3 avg cores)`;
`PFP_ROUTE_PARALLEL ... credit_peak=472,330,240 waves=210 max_wave=730 window=8
windows=471 max_window=8 extent_reserve_peak=4,992,909,080 splits=2315
jobs=592,640`; `refine_encode_batches=471 refine_encode_threads_min=256
refine_waves_min=1 refine_waves_singletons=204 refine_decode_chunk_passes=2790
refine_decode_chunk_tasks=3,211,566`; `root_counted_lane_min=224,908,794 /
max=392,573,654`. The 204 singleton waves (deep-key chains at `max_depth=555`)
mean those windows carry a single split; decode chunking still fills the team,
encode cannot (see §6.3).

## 2. Changes (source diff: 3 files, +119/−43)

| file | change |
|---|---|
| `xsa/runtime/rolling/finite_route64.hpp` | Adds `LookLaneState::reset(U leff)` and reusable pools `look_lane_pool`, `look_task_pool`, `hist_lane_pool`, `hist_task_pool` (grown once to the pass high-water mark, O(pool) tasks); `DecodePlan::task_start` records each lane's contiguous task range. Every decode pass (chunked main, non-chunked main, chunked/non-chunked classify, chunked/non-chunked stop) resets its pooled lane and task states in place inside the existing `omp for` bounds/lane loops or at lane/task loop entry — **no new parallel region or barrier**; the serial `hist.assign`/`hist_lane` fill for the stop merge is 1 MB. Pooled `LookLaneState` reset covers `hist1`, `match`, `minpos`, `bytes` and `lower/higher/lmin/lmax/hmin/hmax` for levels `< leff` (entries ≥ leff are never read before the next reset). Adds the dense next-page fast path in `resolve_spans`: when `pages.base_ranks.empty()` (dense page map, the default byte route) and `page == cur_page+1` with `stripe_base+page < pages.count`, `pages.extra_page(stripe_base+page)` decides whether the page continues the previous rank (same `(rank, PAGE*(page-cur_base)+(tok%PAGE))`) or starts the next rank (`rank=cur_rank+1`, `off=tok%PAGE`, `cur_base=page`); everything else (same page, skipped pages, first batch token, sparse/lexical-superband `base_ranks`) keeps the unchanged `pages.locate` path. |
| `xsa/runtime/rolling/finite_route_bits.hpp` | Adds `Pages::extra_page(U page)` (one flags bit test) used by the dense next-page path. |
| `xsa/tests/route_read_staging_test.cpp` | Extends `MemoView` to rank 8 and adds a non-zero `stripe_base=1` check: ranks 2..8 own a base page plus one extra page behind rank 1's prefix base page; 49 tokens with consecutive offsets, the 31→33 base/extra crossing and rank changes are resolved in 7-token batches with a memo and compared against `pages.locate`/span/rows. `ROUTE_STAGING_TEST_PASS ... memo=ok` unchanged. |

No band, plan byte, range, layout offset, posting byte, encoder rung, extent
reservation, refusal semantic, credit formula, window/wave constant, default
geometry, grant or target changed. The new scratch pools are O(pool) (bounded
by `make_decode_plan`'s `pool*4 + team` task bound) and are the same
`LookLaneState`/`Load` state the passes already allocated per pass; the dense
next-page path is a pure function of the unchanged `Pages` table and returns
the identical `(rank, offset)`. `witness` sampling remains serial: a parallel
variant was implemented and measured (1 GB witness unchanged, **10 GB witness
0.35 s → 1.48 s**, one extra `omp parallel` region per parent under
shared-host load) and reverted.

## 3. Identity, builds, exact pins and parity

Fresh ordinary default builds (`env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin
HOME=/home/erikg CARGO_TARGET_DIR=/tmp/w111-target-<base|cand> cargo build
--release --locked --manifest-path xsa/Cargo.toml -p xsa`):

| identity | base | candidate |
|---|---|---|
| `xsa version --json` | `git=609e3a8f dirty=false source_sha256=93502edb… bundle=2adfca89…` | `git=609e3a8f dirty=true source_sha256=3ff9cb7a… bundle=12c67308…` |
| binary SHA-256 | `77df3471356cd88d3109c89328aa36006f42ff04bdcae7b8bafbf18d921da699` | `b26597f6250691c13209b1168e96dba335c2dcc8a3cad41633a7e5c160859602` |
| bundle `MANIFEST.sha256` | `2adfca897d732a5b45ae9d8f87b59bc6a1d319d630f3c2ab72a51661095d1fd7` | `12c6730849db525f7a2411f1a617b1d6105a09d3e6f30e4d4a2569fa7e31840f` |
| stages / features | 12 / unchanged | 12 / unchanged |

Candidate identity differs only by the three-file diff
(`identity/source-diff.patch`); no `XSA_BUILD_*`/`PFP_*`/`ONE_EXPANSION_*`.

### 3.1 Ordinary default pins (unflagged `xsa build RAW --docs-map MAP -T SCRATCH -o OUT`, `taskset -c 0-255 nice -n 10`)

| fixture | base | candidate | cmp_rc |
|---|---|---|---:|
| 100 MB (`real-v10-map100-S4bZm0`) | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 B | identical | 0 |
| 1 GB (`rolling-build-1g-U4MRhu`) | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 B | identical | 0 |
| 10 GB (`pf-10gb` + `pilemap100`) | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` / 7,780,454,408 B | identical | 0 |

Plans (`range-plan.txt`), ranges and trailers are **byte-identical base vs
candidate and equal to the shipped pins**: 100 MB `84dab417549563c1…`
(1,375 B), 1 GB `2cafff0fb902cac7…` (12,257 B), 10 GB `a25d7b66de28f100…`
(47,106 B). All five compact columns are byte-identical base vs candidate and
equal the shipped pins (`3df1eb19/883a2394/c39cba9b/a514dc3a/4c1799b5` 100 MB;
`6d4b3e6e/5263070b/8c4c96e7/3fef67bd/12ed89a2` 1 GB;
`99a67029/17781cbf/49a0c7ed/861d6002/1d372751` 10 GB). Per-range artifacts
are byte-identical base vs candidate: `chi`, `full/range.*/tail` and
`fragments/frag.*` aggregate SHA-256 equal at 16/16 (100 MB), 142/142 (1 GB),
512/512 (10 GB) (`logs/default/artifact-parity-*.log`); `journal.json` and
`groups.ndjson` differ only in scratch paths and path-derived hashes.

Deterministic geometry/credit/occupancy counters are identical base vs
candidate at every scale: e.g. 10 GB `PFP_ROUTE_PARALLEL ... credit_budget_min=
1,017,905,104 credit_configured=1,017,905,104 credit_peak=438,448,128 waves=3
max_wave=128 window=8 windows=22 max_window=8 extent_reserve_peak=839,751,288
splits=173 jobs=44,288`; `PFP_ROUTE_LOOKAHEAD ... parents=153 passes=153
stops=23 extra_decodes=23 max_children=171 look_bytes=3,682,304`;
`refine_decode_chunk_passes=196 refine_decode_chunk_tasks=225,236
refine_encode_batches=22 refine_encode_threads_min=256`. 1 GB pinned:
`credit_peak=59,619,840`, `windows=2`, `splits=11`, `jobs=1,760`,
`decode_chunk_tasks=9,342`.

## 4. Paired measurements

All pairs ran sequentially on the same host/inputs with the same two binaries;
no other W111 benchmark ran concurrently. Pins, plans, counters and artifacts
are deterministic; wall/CPU are shared-host observations with per-arm load
recorded, not quiet-window claims.

### 4.1 1 GB Route-only default-geometry pairs (40-CPU pinned `taskset -c 0-39`, 3 alternating pairs; load 38–84 on 40 CPUs)

| quantity | base mean (3 arms) | cand mean (3 arms) | ratio |
|---|---:|---:|---:|
| `refine_decode_s` | 0.4214 s (0.423/0.419/0.422) | 0.3850 s (0.382/0.388/0.385) | **0.914× (−8.6%)** |
| `refine_decode_cpu_s` | 14.088 s (14.091/14.033/14.141) | 13.281 s (13.120/13.441/13.283) | **0.943× (−5.7%)** |
| `refine_encode_s` | 0.3644 s (0.370/0.360/0.363) | 0.3486 s (0.326/0.377/0.343) | 0.957× (−4.3%) |
| `refine_encode_cpu_s` | 12.430 s (12.330/12.362/12.597) | 11.984 s (11.784/12.272/11.895) | 0.964× (−3.6%) |
| `refine_s` | 0.9187 s (0.926/0.912/0.918) | 0.8670 s (0.844/0.897/0.860) | **0.944× (−5.6%)** |
| `root_encode_s` (unchanged code) | 1.1863 s | 1.1918 s | 1.005× (noise gauge) |
| arm user+sys CPU | 261.2 s | 253.6 s | 0.971× (−2.9%) |
| `refine_decode_avg_cores` (of 40 CPUs) | 33.44 | 34.50 | +3.2% |
| plan sha | `2cafff0f…` | `2cafff0f…` | exact |

### 4.2 10 GB Route-only default-geometry pairs (`taskset -c 0-255`, 3 alternating pairs; load 58→220, 216→193, 215→213)

| quantity | base mean (3 arms) | cand mean (3 arms) | ratio |
|---|---:|---:|---:|
| `refine_decode_cpu_s` | 3,640.8 s (3636.7/3654.0/3631.8) | 3,431.4 s (3457.0/3520.7/3316.6) | **0.943× (−5.8%)** |
| `refine_encode_cpu_s` | 2,482.8 s (2538.1/2468.5/2441.9) | 2,301.1 s (2291.9/2338.7/2272.5) | **0.927× (−7.3%)** |
| refine CPU (decode+encode) | 6,123.7 s | 5,732.5 s | **0.936× (−6.4%)** |
| `refine_decode_s` (wall) | 17.326 s (18.044/17.126/16.807) | 17.155 s (16.995/17.950/16.521) | 0.990× (noise-limited) |
| `refine_encode_s` (wall) | 14.734 s (15.462/14.534/14.206) | 14.474 s (14.294/15.147/13.981) | 0.982× |
| `refine_s` (wall) | 33.191 s (34.597/32.747/32.228) | 32.743 s (32.406/34.315/31.506) | 0.987× |
| `root_encode_s` (unchanged code) | 14.985 s | 15.889 s | 1.060× (noise gauge) |
| `root_encode_cpu_s` (unchanged code) | 2,558.4 s | 2,499.7 s | 0.977× |
| arm user+sys CPU | 15,625.6 s | 15,232.0 s | 0.975× (−2.5%) |
| `credit_peak` / windows / splits / jobs / batches / chunk tasks | 438,448,128 / 22 / 173 / 44,288 / 22 / 225,236 | identical | exact |
| plan sha | `a25d7b66…` | `a25d7b66…` | exact |

Both paired CPU ratios are consistent in direction in all three pairs; the
unchanged root-encode wall varies ±6% between arms, which bounds wall noise
while host load was 180–220. The full ordinary-default arms are reported for
completeness but their walls are **not** controlled: at 100 MB (14.54 → 16.80 s,
load 73→67), 1 GB (65.03 → 67.34 s, load 65→84 / 83→74) and 10 GB
(**898.5 s / user+sys 82,110 s / maxRSS 232,774,384 KiB** base vs
**858.8 s / 76,524 s / 231,767,112 KiB** cand), the 10 GB base arm's root
encode was host-starved to 15.6 avg cores (`root_encode_s=52.59`) while the
candidate arm saw 89.6 cores (`10.76`), so the −4.4% full-wall delta and the
route CPU delta are dominated by contention, not code; the controlled evidence
is §4.1/§4.2 and the exact pins/counters. 10 GB full-arm route counters:
base `refine_decode 18.47 s / 3,957 CPU-s / 214 cores`, `refine_encode 14.85 s
/ 2,365 CPU-s / 159 cores`, `route_cpu 8,780 s`; cand `refine_decode 21.46 s /
3,036 CPU-s / 141 cores`, `refine_encode 15.84 s / 1,841 CPU-s / 116 cores`,
`route_cpu 7,007 s` — decode/encode CPU fell 23%/22% in the full runs versus
6–7% in paired arms, indicating OMP spin/contention inflation in the base
arm's CPU time; the paired CPU ratios are the honest figure.

## 5. Exactness and validation

- **Pins**: 100 MB / 1 GB / 10 GB pins and external `cmp_rc=0` on every base
  and candidate ordinary-default arm; plans/ranges/trailers/columns/artifact
  parity exact (§3.1).
- **Gates** (`logs/gates/*.log`, all rc 0, candidate binary):
  `route_lookahead.py --skip-synthetic --columns <100m>` (`PASS ... plan_sha=
  c2811632… checks=21`, L=64/128/256, pool 1/4/8/16, credit=262144 arm,
  extent arm, generations/bins and all named refusals, chunked and
  non-chunked paths);
  `parallel_route_refine.py` (`arms=15 checks=14 plan_sha=c2811632…`);
  `wide_lane_accounting_gate.py` (`arms=16 checks=13 plan_sha=d7a7c4f0…`);
  `paged_parallel_construction_gate.py` (`arms=28 checks=28`);
  `paged_construction_route_gate.py` (`arms=18 checks=18`);
  `paged_route_directory_gate.py` (`arms=18 checks=18`);
  `paged_capacity_arm_gate.py` (`arms=8 checks=8`);
  `default_fast_stack_guard.py` (`DEFAULT_FAST_STACK_GUARD_PASS gates=5
  default_unconditional=1 opt_in=0 ...`).
- **C++ units** (`logs/units/`): `ROUTE_STAGING_TEST_PASS cases=8
  batch_credit=ok tails=ok mapped=ok digits=ok memo=ok failures=0` (with the
  new stripe-shifted next-page case), `WIDE_LANE_TEST_PASS`,
  `PAGED_PARALLEL_TEST_PASS`, `PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6`,
  `PAGED_ROUTE_DIRECTORY_TEST_PASS bands=1247 pages=20`.
- **Cargo tests** (`logs/units/cargo-test.log`): `cargo test --release --locked
  --manifest-path xsa/Cargo.toml -p xsa` → `145 passed; 5 failed; 2 ignored`
  — the same five pre-existing baseline failures as merged main
  (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::finish_as_gb_parses_and_defaults`,
  `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias`,
  `chain::tests::wit_ram_over_the_memory_cap_is_refused`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  0 new failures.
- No guard evasion: no env/flag/product-path change, no artifact/scratch shape
  change, `default_fast_stack_guard` passes, no credit/window/geometry
  constant changed, and `logs/gates/route_lookahead.log` shows the
  `credit=262144` arm still passes with identical `credit_peak`.

## 6. Bounded-credit design proposals (not implemented; would exceed current credit)

These are the profile-supported steps to a 10–20% Route reduction. They are
**not** silently allocated; each needs an explicit approved bound.

### 6.1 Per-window routing side array (2 B/posting) — removes the second encode resolve+route and the stop pass

- **Worth**: encode resolve (~54–56%) + route (~16–22%) of encode CPU ≈ 70% of
  2,301–2,483 CPU-s at 10 GB; plus the 23 stop passes (1.70e9 postings, 26% of
  main postings, 2.4–2.9 s of 16.9–18.5 s decode at 10 GB).
- **Design**: the decode main/stop pass already resolves `(pos, len)` and the
  first-divergence `(divk, divx)` for every posting. Store a 16-bit per-posting
  tag per window (at default L=128: `divk` 7 bits + `divx` 9 bits, or directly
  the route index once the child plan is known) in a sequential per-lane array;
  encode reads the tag instead of `resolve_spans` + witness compare, and
  `level_hist` is reconstructed from `(divk,divx)` per posting instead of the
  stop pass.
- **Measured size / credit**: tag bytes = window postings × 2. At 10 GB default
  geometry the window source counts are measured (`logs/profile`, per-window
  `srcsum`): max **559,716,352** postings (window 0) → **1,119,432,704 B**,
  mean 322 M → 644 MB (matching W107's 0.64–0.73 GB estimate), against the
  current `credit_budget_min = 1,017,905,104 B` and `credit_peak = 438,448,128 B`.
  The largest window's tags alone exceed the current budget, and encoder state
  is live in the same window. At 100 GB, `refine_write_offsets=173.38e9` over
  471 windows averages 368 M postings/window → ~736 MB mean, with larger peak
  windows. **Required approval**: either a configured lookahead/encode credit
  of ≥ 2 GiB (explicitly approved), or subdividing `PARALLEL_ROUTE_WINDOW`
  (changes `windows`/`max_window` geometry), or a per-split streaming variant
  (encode a split immediately after its decode while its tags are live: max
  single-parent 10 GB size 212,471,462 postings → 425 MB, inside the current
  1 GiB cap, but per-split encode has only 256 `(split,lane)` jobs and loses
  window-level job pooling — note 204/210 waves are singleton waves at 100 GB,
  where window pooling is already lost).

### 6.2 Stop-pass removal via bounded per-lane divergence-digit histograms

- **Worth**: 86.6% of stop postings at 10 GB have `kstop ≤ 3`; reconstructing
  `level_hist` for those removes ~70% of the stop-pass work (≈ 1.7 s of 16.9 s
  decode wall at 10 GB) with no per-posting storage.
- **Exact rule** (validated algebraically against `lookahead_main_digits` /
  `lookahead_stop_digits`): with the main pass's per-lane histograms,
  `level_hist[d] = divhist[kstop][d] + (d == wdigits[kstop] ? total −
  Σ_{k ≤ kstop}(lower[k] + higher[k]) : 0)` for count and rows, where
  `divhist[k][d]` is the per-lane histogram of `divx` among postings with
  `divk == k`. `kstop = 0` already takes the digit-fallback path.
- **Measured size / credit**: a `Load` (16 B, exact count+rows) table is
  3 × 257 × 16 = **12,336 B/lane** for K=3. The lookahead credit charge is
  `look_unit = team × sizeof(LookLaneState)`; the shipped `route_lookahead.py`
  `credit=262144` arm at team 16 leaves
  `(262,144 − 229,632) / 16 = 2,032 B/lane` of headroom, so even K=1 (4,112
  B/lane) does not fit without changing that arm's budget. **Required
  approval**: raise the declared lookahead credit (e.g. 512 KiB there, ≥ 2 GiB
  configured at 256 lanes) or a separate charged stop-histogram unit.

### 6.3 Encode occupancy on sparse/deep splits (especially 100 GB)

W109 has `refine_encode_avg_cores=95.27` of 256 with `waves_singletons=204` of
210 waves and 471 batches over 471 windows: a deep-key wave carries one split,
its postings lie in a contiguous rank range (few lanes), and encode has one
unsplittable job per `(split, lane)` because `PostingEncoder` state (bit
alignment, high bitmap index, strict increase) is sequential per child stream.
At 10 GB the same mechanism appears in window 0 (one 15.4 M-posting job =
2.0 s of a 2.1 s batch wall, eff 0.54). Splitting a heavy job needs either
per-child-group re-scans (affordable only once route tags exist, §6.1) or an
EF chunk handoff format (not proposed: it changes child stream encoding). With
tags, a heavy `(split, lane)` job can be processed by G threads, each scanning
the decoded rel stream + tags and writing its subset of children in order (G×
cheap rel-decode+tag read, 1/G of `put_sink`) — bounded by child count; this
is the natural encode-occupancy follow-up to §6.1.

### 6.4 Other measured residuals (outside this lane or rejected)

- **Refine encode per-window `munmap`** 1.78–2.62 s serial at 10 GB (12–18% of
  encode wall), proportional to touched PTEs. A persistent mapping was rejected:
  it would keep up to the payload extent resident (14.1 GB at 10 GB, 162.4 GB
  at 100 GB), contradicting W85's bounded mapped window (Route max RSS fell
  335.9 → 226 GB when introduced).
- **Root encode** (31% of Route at 10 GB, `root_encode_s=15.9–52.6`; W109
  243.7 s, 104 avg cores): unchanged here; lane count skew is 1.68–1.75×
  (`root_counted_lane_min/max`) and W85's `MADV_DONTNEED` release measured
  ~440 CPU-s of 2,127 at 10 GB.
- **Witness sampling** 0.35–0.48 s at 10 GB (3.7 s, 790 CPU-s at 100 GB) is
  I/O-latency bound and serial; parallelizing it cost more in region entry
  than it saved (0.35 → 1.48 s at 10 GB) and was reverted.

## 7. Honest 100 GB projection (no 100 GB run)

W109 ordinary-default 100 GB Route build: 1,836.2 s = `root_census 10.0 +
root_plan 0.36 + root_encode 243.7 + refine 1,397.3 (decode 548.5, encode
826.2) + view 165.8 + space/misc 4.4/…`, refine decode 126,328 CPU-s @ 230.3
cores, refine encode 78,705 CPU-s @ 95.3 cores. Applying the paired 10 GB CPU
ratios conservatively:

- refine decode: CPU 0.943× → decode ~517–548 s (the 10 GB wall ratio was
  occupancy/contention-bound at 0.990×; CPU ratio projects ~−30 s wall at
  constant occupancy, plus the per-pass scratch-churn saving grows with pass
  count: 2,790 chunked passes / 3.21 M tasks vs 196 / 225,236 at 10 GB);
- refine encode: CPU 0.927× → ~72,900 CPU-s, encode ~765–826 s (−30 to −60 s);
- root encode / view / census / plan: unchanged.
- **Route build ~1,700–1,760 s (0.926–0.958×, saving ~75–135 s)**; ordinary
  default full 100 GB ~**7,700–7,750 s** against the 6,606 s one-day budget
  (**gap ~1,090–1,150 s**).

This is a modest, exact, within-credit Route refine win, not the 10–20% target;
the remaining Route headroom is §6.1/§6.2/§6.3 and needs the explicit bounded
credit decision. No one-day, Pile, serving, scale or A10/100 GB token claim
follows. No 100 GB run was performed.

## 8. Receipt contents and reproduce

- `README.md`, `metrics/metrics.json`
- `identity/` (git head/status, version JSON base+cand, binary/bundle SHA-256,
  bundle paths, three-file source diff, build logs)
- `logs/default/{base,cand}-{100m,1g,10g}/` (time, load, rc, index sha/size,
  cmp_rc, scratch bytes, plan/ranges/trailer sha, range-fragment
  `stages.stderr` and `route-phases.txt`)
- `logs/default/artifact-parity-{100m,1g,10g}.log`
- `logs/plan-1g-pinned/{base,cand}-{1,2,3}/`, `logs/plan-10g/{base,cand}-{1,2,3}/`
  (Route-only paired arms: time, load, stderr, plan sha)
- `logs/gates/` (Route/wide/paged/default-guard gates), `logs/units/` (C++ units
  and cargo test), `logs/profile/` (uncommitted instrumentation: 1 GB/10 GB
  stderr and `profile-breakdown.txt`)
- `scripts/{run_default.sh,run_plan_pair_1g.sh,run_plan_pair_10g.sh,build_metrics.py,verify_w111.py}`

```
# default builds (no env gates)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w111-target-cand \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# exact pins (fresh scratch, taskset 0-255 nice -n 10; -v omitted, unflagged shape)
scripts/run_default.sh <xsa> <workdir> RAW MAP REF
# 100 MB: /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/{raw,map}
# 1 GB:   /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/{raw,map}
# 10 GB:  /mnt/nvme2n1/erikg/pf-10gb.txt + /mnt/nvme2n1/erikg/pilemap100

# Route-only plan pairs
scripts/run_plan_pair_1g.sh base-1 /path/to/base/range_fragment   # 40-CPU pinned
scripts/run_plan_pair_10g.sh base-1 /path/to/10g/base/range_fragment

# gates/units (100 MB columns)
COL=/mnt/nvme1n1/erikg/w75/full100m_w75/scratch/.xsa-pfp-09e4e778c8b3b753/columns
python3 xsa/tests/route_lookahead.py XSA --skip-synthetic --columns $COL
python3 xsa/tests/parallel_route_refine.py XSA --columns $COL
python3 xsa/tests/wide_lane_accounting_gate.py XSA --columns $COL
python3 xsa/tests/paged_parallel_construction_gate.py XSA --columns $COL
python3 xsa/tests/paged_construction_route_gate.py XSA --columns $COL
python3 xsa/tests/paged_route_directory_gate.py XSA --columns $COL
python3 xsa/tests/paged_capacity_arm_gate.py XSA --columns $COL
python3 xsa/tests/default_fast_stack_guard.py
FLAGS="-std=c++20 -O2 -fopenmp -DPFP_PARALLEL_ROUTE_REFINE -DPFP_PAGED_ROUTE_DIRECTORY -DPFP_WIDE_LANE_ACCOUNTING"
g++ $FLAGS -I xsa/runtime -I xsa -o /tmp/route_read_staging_test xsa/tests/route_read_staging_test.cpp

python3 scripts/build_metrics.py
python3 scripts/verify_w111.py   # W111_VERIFY checks=72 failures=0
```
