# W49: Wires+Run streaming overlap and lane occupancy for the W47 wide256 stack

Base: `main` `ca43524f9df368b52fb3021a5d639053cb242c99` ("docs: plan remaining
one-day, disk, and superband lanes after W47"). Isolated worktree; one writer;
no push/merge.  Per operator steering received mid-run, the W47 five-gate stack
is being promoted to the unconditional default by W56; **this lane adds no new
compile gate and no runtime opt-in flag**.  The overlap and parallel
certificate changes land directly inside the existing one-expansion two-pass
path (the path W56 promotes).  This branch is based before W56, so it was
measured with the five existing W37/W46 gates and envs; rebase/adapt and rerun
after W56 promotion is expected.  No Emender/Tier-2/Architecture-B edits; no
row spools; canonical pins, journal v4, chi-only writer, tail-v2 and refusal
contracts are unchanged.

## 0. Result in one paragraph

The serial Wires→Run schedule is replaced for the all-oversize production
regime by one bounded, work-conserving shared lane pool that scans with the
one-expansion descriptor grid and emits a range as soon as its scan and the
next boundary's first byte allow incremental carry composition.  The ready
batch is bounded by `ready_credit = min(ranges, lanes)` with backpressure;
scan dispatch uses a sliding prefix `scan_window = min(ranges, lanes)`; task
selection is LPT by declared row/load cost; each lane reuses its existing
bounded arena.  Separately, the previously serial single-core
`ONE_EXPANSION_GRID_CERT` build is partitioned across the same configured
lanes with identical `ops/build_after_head/bytes` and code/mixed bytes.  On
the paired wide256 all-oversize 1 GB low-grant arm (512 ranges, L=256):
`RANGE_FRAG_OVERLAP` shows **10.52 s** of scan/emit overlap, **257 ranges
emitted before all scans finished**, `pending_peak=256=ready_credit`,
`credit_hits=248`, lane occupancy **0.8976**, **197–194 avg cores**, and the
null/expected counters and pin exact; Wires+Run phase wall fell 66.58→50.77 s
(0.762×) and helper session wires+run 67.84→52.80 s (0.778×) as a shared-host
observation.  Parallel certificate wall fell from 11.29 s serial CPU to
0.273 s wall at 1 GB stream (41.4×), 9.93→0.449 s at 1 GB retained fallback
(22.1×), and 1.100→0.071 s at 100 MB retained fallback (15.5×), at ~3–4×
CPU cost and ≤0.5% run-CPU impact.  Exact 100 MB `ee8d83b1...` and 1 GB
`5aa10bac...` pins, byte-identical per-range fragments/chi/tail/carries/wires,
journal/resume refusals, chunk writer totals, grid/certificate counters and
`row_expansions=1` are proven on all paired arms.  A 10 GB plan-only arm
reproduces the W46 wide256 plan SHA `a25d7b66...` exactly.  No 100 GB arm was
run; the 100 GB Wires+Run projection is ~5,390–6,244 s (0.70–0.81× W47),
still above the 5,000 s target (and would consume 0.82–0.95× of the full
6,606 s one-day budget by itself), so the remaining blocker is W50 duplicate
order/work plus W48 Route.

## 1. What changed

### 1.1 `xsa/runtime/rolling/wires_run_overlap.hpp` (new, self-contained)

Declared adaptive policy (version 1, no env gate/flags):

* `ready_credit = max(1, min(ranges, max(lanes,1)))`;
* `scan_window = max(1, min(ranges, max(lanes,1)))`;
* `cert_threads = min(256, max(lanes,1))`;
* LPT cost `scan = rows + 8*load`, `emit = 1.35 * scan` (load = sum of job
  descriptor counts in the range, from the shared plan);
* named refusals `PFP_WIRES_RUN_REFUSED kind=...`: `invalid_geometry`
  (zero dimension), `ready_credit`, `scan_window`, `queue_credit`
  (`pending > credit`) — defensive production invariants, not user controls.

### 1.2 `xsa/runtime/bit6/one_expansion_grid.hpp`

`build_cert_parallel(view, codes, m, threads, &wall_s)` partitions head ranks
`1..m` into contiguous chunks across `threads`, writes disjoint
`code[r]/mixed[r]` bytes, and sums per-thread `ops/build_after_head`.  Serial
`build_cert` is unchanged and remains the `threads <= 1` path.  Result
`ops`/`after_head`/`bytes` and every code/mixed byte are identical (checked by
the gate on all arms).

### 1.3 `xsa/runtime/pfp/range_fragment.cpp`

* `children_cpu_s()` adds `RUSAGE_CHILDREN` accounting next to process CPU so
  the streaming phase can report helper+child CPU and avg cores.
* The existing certificate block calls `build_cert_parallel` with
  `wires_run_overlap::cert_threads_for(nlanes)` and logs
  `PFP_WIRES_RUN_CERT parallel=1 threads=... wall_s=... cpu_s=... ops=...
  after_head=... bytes=...`; `ONE_EXPANSION_GRID_CERT` keeps its fields.
* `wires_and_replay_with_engine` computes the adaptive policy and selects the
  streaming branch only when `ONE_EXPANSION_PROTOTYPE` is active (runtime),
  the run is unfused, the repair ledger is off, **every** range exceeds
  `slot_cap`, and every range is a whole-job, non-exact job set whose
  individual `job.d <= slot_cap`.  Otherwise it logs
  `PFP_WIRES_RUN_FALLBACK reason=nonoversize|unsupported_range|repair_ledger`
  and keeps the unchanged existing retained/mixed/fused schedule (parallel
  certificate still applies).  `PFP_WIRES_RUN_POLICY` records
  schedule/lanes/ranges/ready_credit/scan_window/cert_threads/stream.
* Streaming branch: `nlanes` worker threads each own one existing
  `rn::LaneEngine` (total lane memory remains the configured pool; no second
  pool and no lane reallocation between phases).  Workers claim either a scan
  task or a composed emit task under one mutex/condvar; `advance_compose`
  steps `LocalWireComposer` in plan order as soon as `scan[g]` and
  `scan[g+1].first_b/code` exist, backpressured at `pending < ready_credit`;
  scans are chosen LPT inside the sliding prefix window; emissions run
  `emit_range_one` with `retained_offsets=nullptr` (ordinary two-pass replay)
  and write fragment/chi/tail/chi-carry immediately, setting `produced[g]`.
  Tasks are independent: an emit only depends on its own already-finalized
  carry/range, never on another range.  All lane engines, scans, carries and
  bounded queues stay within the existing per-lane grant/slot geometry; no
  retained ordered-slot batch is held across phases, so no slot pinning is
  needed.
* `RANGE_FRAG_OVERLAP`/`RANGE_FRAG_OVERLAP_PHASES` log task/credit/window/
  overlap/occupancy/CPU metrics.  A new `OverlapEmitSummary` is returned to
  the session; when all ranges were emitted by streaming, the session's
  `run` stage adopts them and prints the standard `RANGE_FRAG_RUN ranges=...
  lanes=... rows=... order_calls=... order_desc=... expand_rows=...
  order_s=... expand_s=... wall_s=...` line, preserving existing gate
  parsers and journal flow.  Retained-fallback arms still print
  `RANGE_FRAG_RUN ranges=0 adopted_retained=G`.
* No new compiles gates, no `build_tools.py`/`build.rs` edits, no env
  controls, no journal/tail/spool/format changes.

## 2. Build identity

Both builds use the five existing gates
(`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
XSA_BUILD_WIDE_LANE_ACCOUNTING=1`), `BUILD_JOBS=4`, separate target dirs.

| binary | git / source | xsa SHA-256 | bundle | build wall / CPU / maxRSS |
|---|---|---|---|---|
| base (clean `ca43524f`) | dirty=false, source `99b4bf1c...` | `fe16aa4f5752eb4078ef7a9ba125701ac5abe9842f9784463c80b1c63b60b6d4` | `d4f7767799d791af99845e10d4787aeb33151790a808f0bf2d66f9af442e5c75` | 4:41.15 / user 451.56 s + sys 39.97 s / 3,240,768 KiB |
| W49 branch (same gates, no new gate) | dirty=true, source `ede50ecb...` | `17ccb9b0474dc99bde64e20c5a60b43827058dd54ec172f6fd2a1a1ad23eedc5` | `11324021e302da49baa12a853b62e0a5e401195126cb94a1b7529cec8aa89258` | 4:47.44 / user 353.67 s + sys 24.93 s / 3,223,460 KiB |

Identity files under `identity/` (`base-version.json`, `gated-version.json`,
both build logs/times, binary hashes, `source.sha256`, `git-head.txt`,
`git-status.txt`).

Runtime env for every arm (identical W47 env for base and W49; **no W49 env
flag**): `ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128
PFP_PAGED_ROUTE_DIRECTORY=1 PFP_WIDE_LANE_ACCOUNTING=1`; fused/pool/frontier
envs unset.

## 3. Exact 100 MB / 1 GB pins, artifacts and counters

`xsa/tests/wires_run_overlap_gate.py` checks both work dirs' journal v4 /
chi-only / tail-v2 / complete state / 512-record group log / interior
contexts `text_at_calls=0` / no spool or group artifacts, exact pin and size,
byte-identical per-range `fragments/frag.g`, `full/range.g/{chi,tail,chi-carry,
writer-carry}`, `wires/local.g`, `carries/{carry,full}.g`, `range-plan.txt` and
`ranges.txt`, identical grid/certificate counters and chunk-writer totals, and
either the streaming counters or the unchanged retained counters.  Every gate
PASS (`tests/gate-*.log`):

| arm (base vs W49) | geometry | ranges / eff L | mode | pin | W49 overlap / credit evidence |
|---|---|---|---:|---|---|
| 100 MB wide256 retained | g512 w/L256 target 400k grant 1GiB | 426/256 | retained_fallback | `ee8d83b1...` exact, 3410 artifact files identical | cert `1.0999→0.0710` s wall; `stream=0`, `reason=nonoversize` |
| 1 GB wide256 retained | g512 w/L256 target 4M grant 1GiB | 394/256 | retained_fallback | `5aa10bac...` exact, 3154 artifact files identical | cert `9.9292→0.4486` s wall; `stream=0`, `reason=nonoversize` |
| **1 GB wide256 all-oversize** | g512 w/L256 target 500k grant 64MiB | **512/256** | **stream** | `5aa10bac...` exact, 4098 artifact files identical | **overlap 10.524 s, emit-before-all-scans 257, pending_peak 256=credit, credit_hits 248, lane occupancy 0.8976, 194.3 avg cores** |
| 1 GB g16 forced-oversize | g16 w64 L16 target 10,000,006 grant 1GiB | 16/16 | stream | `5aa10bac...` exact, 130 artifacts identical | K=L; overlap 0.000 s, pending_peak 16=credit, occupancy 0.8282 |
| 100 MB g4 forced-oversize | g4 w16 L16 target 1M grant 1GiB | 4/4 | stream | `ee8d83b1...` exact, 34 artifacts identical | K=L; overlap 0.000 s, pending_peak 4=credit, occupancy 0.8646 |
| 100 MB g4 L2 overlap | g4 w16 L2 target 1M grant 1GiB | 4/2 | stream | `ee8d83b1...` exact, 34 artifacts identical | **overlap 28.184 s, emit-before-all-scans 1, pending_peak 2=credit, credit_hits 2, occupancy 0.8547** |

Exact counter evidence on every stream arm: `RANGE_FRAG_WIRES expand_rows=0
expand_s=0.000000 order_calls=jobs order_desc=938,179,281 (1 GB) /
95,434,516 (100 MB)`, `RANGE_FRAG_OVERLAP` and `RANGE_FRAG_RUN` both report
`rows=corpus_n` (`1,000,000,665` / `100,000,503`), `expand_rows=corpus_n`,
`order_calls=jobs`, `order_desc` equal to the baseline Run counters;
`RANGE_FRAG_RETAIN retained_ranges=0 nonretained_ranges=G replayed=0
replay_rows=0`; `closed_runs` equals `RANGE_FRAG_WIRES runs`
(`368,036,627` / `38,647,521`), stride-6 m11 seed matches, `ownership=1`,
`fallback=0`, `exact_jobs=0`, `position_reads=0`, `cache_verify_mismatches=0`;
`ONE_EXPANSION_WRITER` totals and `ONE_EXPANSION_CHUNK_MERGE` equality are
identical; row expansions are exactly one (scan 0 + emit `corpus_n`).  The
retained-fallback arms preserve every retained counter (`retained_ranges=G`,
`replayed=G`, `replay_rows=corpus_n`, `adopted_retained=G`, same order/expand
counts) and all artifacts byte-identical, differing only in the parallel
certificate timing/log.

Journal/resume/refusal contract: `xsa/tests/range_fragment.py` fresh+resume
gate on the W49 binary with the overlap path active (`groups=4`, workers 16,
lanes 4) passes `PASS range-fragment journal: exact=ee8d83b1... groups=4
refusals=plan/Wires/groups/chi/writer-mode/journal/group-log`
(`tests/range-fragment-journal.log`, evidence under
`tests/range-fragment-journal-evidence/`).  No producer session ran on a
refusal; no row spool/sideband/transport/runs file exists.

## 4. Occupancy, CPU/wall, memory and load observations

All arms ran on the shared host with concurrent lanes W48/W50/W52/W56; load1
sampled between 24.1 and 266.7 (plus peaks ~268 seen by deeper samplers).
Every arm's `samples.tsv` (0.2–0.5 s `smaps_rollup` sampler) and `summary.json`
records load before/after, GNU user/sys, max RSS, PSS/RSS/anon/file peaks and
thread peaks.  **These are shared-host observations, not controlled speedup
claims.**  Key paired numbers (`metrics/deltas.tsv`, `metrics/arms.tsv`):

| pair | base wall s | W49 wall s | Wires+Run phase base → W49 | ratio | cert base serial CPU → W49 wall (speedup) | W49 overlap / occupancy |
|---|---:|---:|---|---:|---|---|
| 100 MB wide256 retained | 19.44 | 16.31 | 5.743 → 5.421 | 0.944 | 1.100 → 0.071 (15.5×) | fallback (cert only) |
| 1 GB wide256 retained | 112.58 | 97.46 | 59.393 → 45.790 | 0.771 | 9.929 → 0.449 (22.1×) | fallback (cert only) |
| **1 GB wide256 lowgrant stream** | 154.52 | 143.09 | **66.581 → 50.767** | **0.762** | 11.290 → 0.273 (41.4×) | **overlap 10.524 s, 257 before all scans, pending 256, occupancy 0.8976, avg cores 194.3** |
| 1 GB g16 oversize | 296.36 | 325.50 | 266.654 → 293.273 | 1.100 | 16.074 → 2.141 (7.5×) | K=L, no overlap; W49 ran at load1 peak 210 vs base 162 |
| 100 MB g4 oversize | 88.60 | 59.21 | 80.123 → 53.882 | 0.672 | 1.663 → 0.422 (3.9×) | K=L, no overlap; shared-host load varied |

Memory/CPU peaks (GNU max RSS KiB / sampled PSS / PSS_anon / PSS_file):

| arm | max RSS | PSS peak | PSS anon | PSS file | helper user CPU s |
|---|---:|---:|---:|---:|---:|
| 100 MB wide256 base | 6,429,400 | 6,801,627 | 6,571,648 | 220,289 | 1,135.6 |
| 100 MB wide256 W49 | 6,354,108 | 6,712,520 | 6,486,968 | 220,163 | 1,077.2 |
| 1 GB wide256 base | 48,247,964 | 48,264,875 | 46,145,724 | 2,203,067 | 7,667.1 |
| 1 GB wide256 W49 | 48,184,676 | 48,159,921 | 45,943,616 | 2,203,100 | 6,913.9 |
| 1 GB lowgrant base | 11,543,312 | 11,926,710 | 9,687,476 | 2,203,213 | 16,573.3 |
| 1 GB lowgrant W49 | 13,129,444 | 13,486,752 | 11,306,880 | 2,203,397 | 16,392.7 |
| 100 MB g4 base | 574,696 | 579,464 | 359,204 | 220,323 | 264.5 |
| 100 MB g4 W49 | 616,920 | 598,581 | 378,048 | 220,545 | 186.9 |

The streaming arm keeps all scans/carries and reuses one 256-lane pool, so
max RSS is ~1.6 GiB higher than the base two-phase arm at 1 GB lowgrant
(11.54→13.13 GiB) and PSS anon 9.69→11.31 GiB, still bounded by the same
per-lane grant/arena (`RANGE_NATIVE_POOL` unchanged); retained-fallback arms
are within noise (±0.1%).  Parallel certificate uses ~3–4× CPU for a
15–41× wall reduction (100 MB 1.10→3.83 CPU s; 1 GB retained 9.93→42.44;
1 GB stream 11.29→34.56), which is ≤0.5% of helper CPU on these arms and
fills otherwise idle lanes before scans start.

Scheduling exploration used the W47 per-range logs: scan wall correlates 0.643
with `rows + 8*load` (`load` alone 0.643; `rows` alone 0.530) and emit wall
correlates 0.668; the mean emit/scan ratio is 1.35×.  LPT therefore orders both
scan and emit tasks by the same row/load shape with the emit weight, avoiding
the tail imbalance of FIFO/early-heavy ordering while the sliding prefix keeps
early carries composable.  No alternate-schedule arm was measured under load;
the adaptive LPT policy is the one gated here.

Occupancy accounting details on the wide256 stream arm:
`RANGE_FRAG_OVERLAP_PHASES schedule=lpt stream_wall_s=48.921123
scan_wall_sum=5713.623383 emit_wall_sum=5527.138106 lane_occupancy=0.897551
proc_cpu_s=9176.133133 child_cpu_s=331.320095 total_cpu_s=9507.453228
avg_cores=194.342496 first_emit_start_s=16.502246 last_scan_end_s=27.025832
last_emit_end_s=47.850932 overlap_s=10.523587 emit_before_all_scans=257
pending_peak=256 ready_queue_peak=249 credit_hits=248 scan_inflight_peak=256
ready_credit=256 scan_window=256`.  On the L=2 100 MB arm
`pending_peak=ready_credit=2`, `ready_queue_peak=1`, `credit_hits=2`,
`overlap_s=28.184 s`, proving backpressure and shared-pool work conservation
at a small credit.

## 5. 10 GB plan-only exact

`plan-10g/` (gated W49 binary, exact W46 wide256 geometry: raw
`/mnt/nvme2n1/erikg/pf-10gb.txt`, map `pilemap100`, columns d10g, groups 512,
workers/lanes 256, target 100,000,000, grant/cap 1 GiB, `--range-native-plan`,
`taskset -c 0-255`, shared host load1 212.13 at completion — not a quiet
window):

* `RANGE_FRAG_PLAN n=10,000,000,001 m=318,164,488 jobs=993 ranges=512
  requested=512 target=100,000,000`;
* capacity clamp `requested_target=100,000,000 capacity_target=16,579,293
  target=16,579,293 action=clamp`, `slots=22,105,725 -> 22,104,849`;
* `RANGE_NATIVE_PLAN_REFINE jobs=993 scans=0 exact=0 decodes=9,129,290,112
  slots=22,104,849`, `RANGE_FRAG_PLAN_PHASES plan_s=21.823155`, Route build
  `wall_s=136.438227 cpu_s=14,232.730291`, helper session wall
  `158.821641 s`, GNU wall `3:10.15`;
* plan SHA **`a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd`**,
  byte-identical to the W46 wide256 10 GB plan (`plan-10g/plan.sha256`).
  No plan/Route code was changed; W49 preserves the plan exactly.

No 10 GB full run was launched: the shared host ran concurrent W48/W50/W52/W56
jobs (load1 24–266; W20's 10 GB full prior evidence took 35–40 min at L=32),
so full 10 GB was not affordable as a paired quiet window.  No 100 GB run was
launched (lane stop condition).

## 6. 100 GB Wires+Run projection (analytic from W47 + measured ratios)

W47 full 100 GB wide256 phases (`full-100g-wide256-accounting`): Wires
4,205.45 s = certificate ~1,581.21 s serial + oversize scan 2,622.288 s +
compose/save/lane_prep ~1.956 s; Run 3,461.098 s; Wires+Run 7,666.549 s.
Per-range wall sums are 582,662.789 s scan + 786,800.285 s emit =
1,369,463.074 lane-s; at 256 lanes the ideal merged body is 5,349.465 s.
`metrics/projection.json`:

| projection | cert wall s | body s | Wires+Run s | vs W47 7,666.5 | vs 5,000 target | vs 6,606 budget |
|---|---:|---:|---:|---:|---:|---:|
| conservative (no body gain, cert 10×) | 158.1 | 6,083.4 | 6,243.5 | 0.814× | 1.249× | 0.945× |
| measured 1 GB body ratio 0.915×, cert 10× | 158.1 | 5,567.9 | 5,728.0 | 0.747× | 1.146× | 0.867× |
| ideal occupancy body, cert 20× | 79.1 | 5,349.5 | 5,430.5 | 0.708× | 1.086× | 0.822× |
| ideal occupancy body, measured cert 41.4× | 38.2 | 5,349.5 | 5,389.6 | 0.703× | 1.078× | 0.816× |

Honest reading: parallel certificate removes ~1,400–1,540 s of single-core
Wires wall with a 3–4× CPU trade; streaming overlap removes phase-tail idle and
starts replay during scan (measured 10.5 s overlap on the 1 GB wide256 arm,
257 ranges emitted before all scans finished) and keeps all lanes occupied on
one bounded pool (0.8976 lane occupancy, 194 avg cores).  Even at 100% lane
occupancy the merged Wires+Run body cannot fall below 5,349.5 s, so
Wires+Run ≤5,000 s cannot be achieved by overlap/occupancy alone on W47's
current work — W50's single-order/carry-independent work reduction (or a
reduction in duplicate order/expand work) is still required, together with
W48 Route improvements, before one-day is reachable.

## 7. Tests, refusals and Lean invariant

* `xsa/tests/wires_run_overlap_test.cpp` (`g++ -std=c++17 -O2 -I xsa/runtime`):
  `WIRES_RUN_TEST_PASS comparisons=ok refusals=ok failures=0`
  (`tests/unit-build.log`, `tests/unit-wires-run.log`).  Covers adaptive
  ready-credit/scan-window/cert-thread/queue-bound values across geometries
  (512/256, 4/16, 512/0, cert cap 512→256, queue bound 4096/16→128), policy
  schedule/fields, and named refusals:
  `PFP_WIRES_RUN_REFUSED kind=invalid_geometry term=ready_credit_zero_dimension`,
  `kind=invalid_geometry term=scan_window_zero_dimension`,
  `kind=queue_credit term=pending_exceeds_ready_credit` (over-credit and
  zero-credit).
* `lean/WiresRunOverlap.lean` (core Lean only, no Mathlib/sorry; registered in
  `lean/lakefile.lean`): `readyCredit`/`scanWindow`/`certThreads`/
  `maxQueueBound`/`pending`; theorems `readyCredit_pos`,
  `readyCredit_le_lanes`, `readyCredit_le_ranges`, `scanWindow_pos`,
  `certThreads_pos`, `certThreads_le_cap`, `certThreads_le_lanes`,
  `pending_step_le_credit`, `pending_le_credit_of_step`,
  `maxQueueBound_ge_one`, `readyCredit_le_queueBound`.  `lake build
  WiresRunOverlap` passes; `#print axioms` shows only
  `[propext, Classical.choice, Quot.sound]` (`lean/lean-build.log`,
  `lean/lean-axioms.log`).
* `xsa/tests/range_fragment.py` fresh+resume+refusal gate on the overlap path:
  PASS (see §3).
* `xsa/tests/wires_run_overlap_gate.py` exact paired gates: PASS on all six
  arms (`tests/gate-*.log`).
* Default no-gate syntax compile of `range_fragment.cpp` (all five compile
  gates/macros omitted, `-fsyntax-only`): `rc=0` (`tests/default-syntax.log`),
  confirming the unconditional `OverlapEmitSummary`/header include and helpers
  compile on the default path; no behavior changes occur there.
* Not rerun here: default no-gate `cargo test` and the default-path gate
  (`W56 promotion` is being merged separately; this branch's changes are in
  the existing one-expansion path, `build_tools.py`/`build.rs` are untouched,
  and rebase/rerun after W56 is required).

## 8. Files

Source/test/Lean:
- `xsa/runtime/rolling/wires_run_overlap.hpp` (new)
- `xsa/runtime/bit6/one_expansion_grid.hpp`
- `xsa/runtime/pfp/range_fragment.cpp`
- `xsa/tests/wires_run_overlap_test.cpp` (new)
- `xsa/tests/wires_run_overlap_gate.py` (new)
- `lean/WiresRunOverlap.lean` (new), `lean/lakefile.lean`

Receipt (`gates/receipts/pfp-scale/range-native-proof/slice-primitive/
boundary-fragment/wires-run-overlap-w49/`):
- `README.md`, `commands.txt`
- `identity/`: base/gated version JSON, binary hashes, build logs/times,
  `source.sha256`, `git-head.txt`, `git-status.txt`
- `scripts/`: `run_arm.py`, `collect_metrics.py`
- `full-100m/{base,overlap}/` (wide256 retained fallback, gate log)
- `full-1g/{base,overlap}/` (wide256 retained fallback, gate log)
- `full-1g-lowgrant/{base,overlap}/` (**wide256 all-oversize streaming**,
  samples/summary/stages/gate log)
- `full-1g-oversize/{base,overlap}/` (g16 forced-oversize streaming)
- `full-100m-g4/{base,overlap,overlap-l2}/` (g4 forced-oversize streaming,
  L16 and L2 overlap/backpressure arms)
- `plan-10g/` (plan SHA, stages, time, load)
- `tests/`: unit/Lean/gate/journal logs + journal refusal evidence
- `metrics/`: `arms.json`, `arms.tsv`, `deltas.json`, `deltas.tsv`,
  `projection.json`
- `lean/`: `lean-build.log`, `lean-axioms.log`

## 9. Remaining gaps / blockers

1. **One-day target not met by W49 alone:** projected Wires+Run
   5,390–6,244 s (0.70–0.81× W47 7,666.5 s); even ideal 256-lane occupancy
   on the existing duplicate order/expand work bottoms out at 5,349.5 s body.
   W50 single-order/carry-independent fragments and W48 Route remain
   required; Wires+Run ≤5,000 s is **not** claimed.
2. **No 100 GB and no 10 GB full run** in this lane: 100 GB prohibited; 10 GB
   plan-only exact (`a25d7b66...`) and paired 100 MB/1 GB exact gates were
   run under shared-host contention (load1 24–266).  W47 100 GB projection is
   analytic + measured-ratio based, not a fresh full gate.
3. **Streaming overlap applies only to all-oversize, whole-job, non-exact,
   unfused ranges with the repair ledger off.**  Retained/mixed/unsupported
   inputs fall back to the unchanged existing schedule (parallel certificate
   only).  Extending streaming to retained/mixed ranges would require pinning
   retained slot batches to lanes and is not implemented.
4. **Parallel certificate CPU trade:** measured 3–4× certificate CPU for
   15–41× wall reduction; at 100 GB the 3.18 B-head scan's memory-bandwidth
   scaling is unmeasured (projected cert wall 38–158 s).  A 100 GB full gate
   must verify it does not contend with anything else (certificate runs
   before scans, so no logical overlap; host co-tenancy still matters).
5. **Small `K == lanes` arms show zero overlap** when range 0's scan is the
   last to finish (`emit_before_all_scans=0`); overlap requires completed
   consecutive prefix pairs while later scans remain.  The L=2/K=4 and
   wide256/K=512 arms demonstrate both backpressure and substantive overlap.
6. **W56 promotion rebase pending:** this branch is pre-W56; the W49 changes
   are inside the existing `ONE_EXPANSION_PROTOTYPE` path, with no new gate or
   flag.  After W56 promotes the five-gate wide256 stack unconditionally,
   rebase/adapt and rerun the exact ladder (and cargo test/default gate).
7. **Shared-host timing noise:** all wall/CPU/occupancy comparisons are
   observations with recorded load, not quiet-window claims; concurrent
   lanes W48/W50/W52/W56 ran during the measurements.
