# W105 — Wires+Run compute/occupancy optimization (ordinary default byte path)

Base: `main` `7106d18e86aa496468b81929e19e57c64fa79e4a` ("receipt: bind Emender
W104 acceptance/merge decision and merged-main receipt"). Isolated worktree;
one writer; **no push/merge**. Scope was the ordinary default byte `xsa build`
performance only: no token/XSTK2/A10 edits, no hidden flags/env opt-ins or
alternate product paths, no guard evasion or string tricks, no 100 GB run, no
Pile run. Changes are in the unconditional default Wires+Run path and keep one
order pass / one row expansion, bounded credits, bounded memory (no
corpus-proportional RAM), exact bytes and the canonical 100 MB / 1 GB / 10 GB
pins. All commands used `env -i` with no `XSA_BUILD_*`, no `PFP_*`, no
`ONE_EXPANSION_*` except the explicit `ONE_EXPANSION_VERIFY_WIRES=1` verify arm.

## 0. Result in one paragraph

A temporary profile (not committed) of the default Wires+Run job pipeline at
100 MB and 1 GB showed that the two largest non-row work items were (1)
resolving descriptor key spans `O(log n)` times per comparison inside the
exact tie sort (and cache misses across the staged ordinal → phrase-id →
offset chain in the order visit) and (2) resolving a descriptor key span for
every singleton expansion group even when the sideband path uses only the
slot's stored 16 key bytes or the job prefix bytes. W105 implements two
default-path reductions: **staged batched span lookup** plus **k2-first exact
tie sorting with a bounded per-lane cached-span comparator** (replacing
repeated live span lookups), and **lazy singleton sideband key resolution**
(the key span is loaded only if a byte actually needs it). On matched 1 GB
job-pipeline arms the Wires+Run stream wall fell **27.28 → 22.77 s (0.835x,
-16.5%)** at 160 lanes and **22.45 → 19.81 s (0.882x, -11.8%)** at 256 lanes;
stream total CPU fell **4,339 → 3,152 s (0.726x)** and **4,051 → 3,029 s
(0.748x)**; `order_s` fell **0.551–0.597x**, while `grid_s` is semantically
unchanged (all `ONE_EXPANSION_GRID` counters identical; the wall is shared-host
noise). At 10 GB ordinary default the full build was exact on
`5f133df3…`/`7,780,454,408 B` with `cmp_rc=0`, Wires+Run session wall
**844.61 → 735.65 s (0.871x)**, Wires stage **426.20 → 341.94 s (0.802x)**,
Run session **303.93 → 283.25 s (0.932x)**, whole wall **18:37.16 → 16:58.71
(0.912x)**, and user+sys CPU **100,904 → 83,008 s (0.823x)**. All exact pins
are unchanged: 100 MB `ee8d83b1…`/91,598,584 B, 1 GB `5aa10bac…`/846,903,896 B,
10 GB `5f133df3…`/7,780,454,408 B; 10 GB artifact parity is **2,564/2,564
byte-identical** (plan/ranges/512 fragments/chi/tail/wires/carries/state), and
100 MB/1 GB W62 gates pass with baseline artifacts identical. Honest 100 GB
projection (no 100 GB run): Wires+Run **≈3.57–3.77 ks** (0.835–0.882x W92
4,271.7 s), full ordinary default **≈7.84–8.04 ks** (1.19–1.22x the 6,606 s
one-day budget; W92 was 8,549 s = 1.294x), so one-day remains blocked by
roughly **1.2–1.4 ks** (plus remaining Route/prep/sink-chain work).

## 1. Profiling the ordinary-default Wires+Run path (temporary instrumentation)

The profile used a temporary, uncommitted instrumentation build of the base
code (all timers/counters added only for this measurement and removed before
the candidate diff): per-stage `order_visit`/`order_sort`/`radix`/`tie`/mono
timers, descriptor-run statistics, grid/expand key-load and comparator
fallback counts, and `FragRowSink` encode/sideband/tee timers. It was run with
the default session geometry (`run-native`, `BOUNDARY_M20_SIDEBAND=1`) on the
100 MB (`16` lanes, target `1e6`) and 1 GB (`160` lanes, target `904789`)
exact fixtures. Raw profile lines: `logs/profile-summary.txt`.

### 1.1 1 GB session profile (baseline code, instrumented)

| measurement | value | note |
|---|---:|---|
| `order_s` total | 1,571.7 thread-s | `order_visit` 945.6 + `order_sort` 621.2 + monotonic check 4.9 |
| — `order_sort` split | radix 49.3, tie 571.9 | tie std::sort is 92% of sort, 36% of order |
| — descriptors | 938,179,281 | `payload=40`, `pair=1` |
| — exact comparator | 5.179 B keycmp, 1.130 B textcmp | each textcmp re-resolves two live key spans |
| — equal-k1 runs | 70.77 M runs / 768.5 M elements, max 872,156 | 82% of descriptors sit in k1 ties |
| — equal-(k1,k2) runs | 72.80 M runs / 350.2 M elements, max 839,777 | these runs need exact suffix comparison |
| `grid_proc_s` | 648.3 thread-s | 210.6 M key loads, 165.8 M cmp fallbacks, 137.8 M seam fallbacks |
| `expand_s` total | 2,191.2 thread-s | `pipe_block` 738.4; active 1,452.8 |
| — expand key loads | 964.4 M | ~630 M are singleton `ensure_key` before `side_for` |
| — expand cmp/seam fallbacks | 165.7 M / 137.8 M | tie/seam span comparisons |
| — `union_group` | 481.2 thread-s | 31.47 M tie/union groups |
| `sink_s` | 448.8 thread-s | encode 30.2, sideband 5.7, tee+flush 278.9 (tee includes child-pipe blocking) |
| `child_cpu_s` | 324.3 s | two child consumers per active range |

The 100 MB profile shows the same shape (`payload=34`): `order_s` 43.96 with
`order_visit` 18.49 and `order_sort` 25.10 (radix 3.53, tie 21.57), 86.6 M
`textcmp` for 95.4 M descriptors; `grid_key_loads` 18.9 M; expand key loads
99.2 M (≈75 M singleton `ensure_key`). These numbers identify the two
reductions below; they are profiling evidence, not a timing baseline.

## 2. Changes (source diff: 4 files, +107/-7)

All edits are in the ordinary default path. No flag, env switch, alternate
builder or product path is added; no geometry/credit/pool arithmetic changes;
no new persistent artifact or scratch file is written.

* `xsa/runtime/rolling/raw_rank_view64.hpp`
  * `View::span_batch_offsets(ranks, offs, p, len, next, n)` (bounded `n<=64`):
    groups the independent `ordinal` loads, then the `parse` phrase-id loads,
    then the `vocab` offset loads for a batch, preserving exactly the
    `word_for_span`/`plan.span` fields and assertions. Non-dictionary views use
    the existing `word(r)` path.
* `xsa/runtime/rolling/finite_emit_refine.hpp`
  * `PlannerT::span_batch(...)`: batched `span()` form (chunks of 64), using
    `View::span_batch_offsets` when available and falling back to `span()`.
  * `PlannerT::visit_batched(job, action)`: streams job tokens in batches of
    64, resolves their spans in batch, then applies the identical filter /
    coverage logic and action order as `visit()`. Descriptors are still visited
    once and every span/assertion/side effect is preserved.
* `xsa/runtime/rolling/finite_emit64.hpp`
  * `side_for(..., bool key_ready=true)` now resolves the key span lazily from
    the slot when `key_ready=false`; the singleton expansion path no longer
    calls `ensure_key()` before `side_for`, because the slot's 16 stored key
    bytes plus the job prefix bytes cover the 9-byte sideband extent whenever a
    slot is present (the live key is resolved only on the exact fallback path
    that needs bytes past that prefix). Union/exact-window callers keep the
    already-live key span.
  * `order()` uses `visit_batched` for its single descriptor visit.
  * `sort_slots` non-dynamic path now first orders equal-k1 runs by the inline
    second key word `k2` (cheap Slot-only comparisons), then calls
    `exact_sort_k12` on each equal-(k1,k2) run. `exact_sort_k12` batches one
    span load per descriptor into a bounded per-lane cache (`EXACT_CACHE_MAX =
    8192` entries, ≈160 KiB/lane worst case) and compares cached spans with the
    same `cmp_from` suffix comparator from `known+16` where the stored 16 bytes
    prove the shared prefix. Runs larger than the cache cap use the unchanged
    live-span exact comparator (exact fallback). Equal-key descriptor order is
    not semantically observable (all counters/artifacts identical; see §4).
* `xsa/runtime/bit6/one_expansion_grid.hpp`
  * `order_cached` uses `visit_batched`; everything else (GridAccum, run grid,
  Wires composition, expansion, sink) is unchanged.

## 3. Paired measurements (shared host; loadavg recorded)

All timings are shared-host observations, not controlled speedup measurements.
Each pair ran sequentially on the same host with the same binaries/inputs; no
other benchmark of ours ran concurrently. Pins/artifacts/counters are
deterministic. `stream` = `RANGE_FRAG_OVERLAP_PHASES.stream_wall_s`;
`cpu` = `total_cpu_s` (helper proc + child CPU). `order/grid/expand` are
`RANGE_FRAG_JOB_PIPELINE` thread-s sums. Full arms use prebuilt exact columns
(`--range-native-internal`), so they cover Wires+Run + Route/fold/assembly but
not parse/lift/vocab prep.

### 3.1 1 GB job-pipeline 160 lanes (g160 w160 l160 target 904789)

| quantity | base | candidate | ratio |
|---|---:|---:|---:|
| loadavg before → after | 27.87→81.19 | 81.19→89.44 | shared host |
| stream wall | 27.280 s | **22.769 s** | **0.835x (-16.5%)** |
| stream total CPU | 4,339.39 s | **3,151.97 s** | **0.726x (-27.4%)** |
| `order_s` | 1,622.51 | **968.50** | **0.597x** |
| `grid_s` | 674.66 | 714.72 | 1.059x (all grid counters equal; load noise) |
| `expand_s` (pipe_block) | 2,403.57 (838.96) | 1,974.75 (975.53) | 0.822x (active 0.639x) |
| `sink_s` / `drain_wait_s` | 492.89 / 146.51 | 407.72 / 86.75 | 0.827x / 0.592x |
| GNU wall / user+sys CPU | 64.93 s / 6,834.2 s | 59.68 s / 5,547.1 s | 0.919x / 0.812x |
| max RSS | 11,863,620 KiB | 11,918,756 KiB | 1.0046x (+55 MiB) |
| pin / artifacts / W62 gate | `5aa10bac…` | `5aa10bac…` | PASS, baseline artifacts identical |

### 3.2 1 GB job-pipeline 256 lanes (g512 w256 l256 target 500000)

This is the closest measured geometry to the 100 GB all-oversize default
(job pipeline active, 256 lanes, 512 ranges, 32 active range slots).

| quantity | base | candidate | ratio |
|---|---:|---:|---:|
| loadavg before → after | 6.02→83.86 | 83.86→108.69 | shared host |
| stream wall | 22.454 s | **19.805 s** | **0.882x (-11.8%)** |
| stream total CPU | 4,050.88 s | **3,029.40 s** | **0.748x (-25.2%)** |
| `order_s` | 1,637.63 | **902.07** | **0.551x** |
| `grid_s` | 632.74 | 696.80 | 1.101x (all grid counters equal; load noise) |
| `expand_s` (pipe_block) | 2,153.48 (759.00) | 2,070.49 (1,106.05) | 0.961x (active 0.692x) |
| `sink_s` / `drain_wait_s` | 470.16 / 162.89 | 420.72 / 98.40 | 0.895x / 0.604x |
| GNU wall / user+sys CPU | 101.13 s / 12,586.2 s | 92.00 s / 11,096.7 s | 0.910x / 0.882x |
| max RSS | 14,410,940 KiB | 14,511,388 KiB | 1.0070x (+98 MiB) |
| pin / artifacts / W62 gate | `5aa10bac…` | `5aa10bac…` | PASS, baseline artifacts identical |

All `ONE_EXPANSION_GRID` semantic counters are identical base-vs-candidate on
both 160/256 arms (`view_ops=198,688,301`, `position_reads=0`,
`pos_singletons=741,837,494`, `zero_singletons=25,336,659`,
`ties=31,474,599`, `successor_reads=194,792,878`, `span`, `heap_ops`,
`run_seam_calls`, `run_position_reads`, `run_lce_calls`,
`run_prev_lcp_calls`, `sweep_witness_raises`, `cache_verify_mismatches=0`,
`order_cached=912,842,622`, `order_monotonic_checks`, `rows`, `local_runs`,
`closed_runs`, `m11_samples_seed`). The `grid_s` wall delta is therefore not
extra work; it tracks shared-host load (the same grid runs identical code and
counters).

### 3.3 100 MB job-pipeline 16 lanes (g16 w16 l16 target 1000000)

| quantity | base | candidate | ratio |
|---|---:|---:|---:|
| loadavg before → after | 43.09→36.67 | 36.67→31.94 | shared host |
| stream wall | 12.856 s | **10.398 s** | **0.809x (-19.1%)** |
| stream total CPU | 154.00 s | **126.10 s** | **0.819x (-18.1%)** |
| `order_s` | 41.92 | **29.86** | 0.712x |
| `grid_s` | 24.70 | 24.36 | 0.986x |
| `expand_s` | 68.49 | 54.76 | 0.800x |
| GNU wall / max RSS | 17.33 s / 2,098,788 KiB | 15.11 s / 2,110,244 KiB | 0.872x / 1.0055x |
| pin / W62 gate | `ee8d83b1…` | `ee8d83b1…` | PASS, baseline artifacts identical |

Session-only (no Route/fold/assembly) 100 MB pair is in
`metrics/metrics.json` (`session-100m`): stream wall 12.949 → 10.116 s
(0.781x), total CPU 153.21 → 126.09 s (0.823x), order 41.97 → 30.18 s
(0.719x). The 1 GB session pair (`session-1g`) is stream 27.073 → 22.246 s
(0.822x), CPU 4,208.67 → 3,052.91 s (0.725x), order 1,579.61 → 927.52 s
(0.587x).

### 3.4 Ordinary default full `xsa build` pins (no internal flags)

Each pair ran the ordinary default command `xsa build RAW --docs-map MAP -T
scratch -o out/index` (no `--pfp`, no `--range-native-*`, no expected-pin flags,
no private env). Reference containers were compared externally with `cmp`.

| fixture | base pin/size | candidate pin/size | cmp_rc | GNU wall base→cand | user+sys CPU base→cand | max RSS base→cand |
|---|---|---|---:|---:|---:|---:|
| 100 MB (`real-v10-map100`) | `ee8d83b1…` / 91,598,584 | `ee8d83b1…` / 91,598,584 | 0 / 0 | 17.90→16.93 s (0.946x) | 209.22→197.47 s (0.944x) | 3,257,708→3,270,856 KiB |
| 1 GB (`rolling-build-1g`) | `5aa10bac…` / 846,903,896 | `5aa10bac…` / 846,903,896 | 0 / 0 | 83.34→81.34 s (0.976x) | 4,058.63→4,205.32 s (1.036x) | 49,987,420→49,957,128 KiB |
| 10 GB (`pf-10gb`, pilemap100) | `5f133df3…` / 7,780,454,408 | `5f133df3…` / 7,780,454,408 | 0 / 0 | **1,117.16→1,018.71 s (0.912x)** | **100,904.5→83,007.9 s (0.823x)** | 232,962,204→232,719,148 KiB (0.9990x) |

Ordinary default 100 MB/1 GB resolve to the retained/nonoversize fallback
geometry (16/142 ranges), while ordinary default 10 GB is the mixed
retained/oversize shape. In the 10 GB pair the helper stages were:

| 10 GB helper stage | base | candidate | ratio |
|---|---:|---:|---:|
| Route build (`RANGE_FRAG_ROUTE_BUILD`) | 67.71 s | 62.82 s | 0.928x (untouched path; load) |
| Plan | 26.87 s | 28.89 s | 1.075x |
| Wires phase (`RANGE_FRAG_WIRES_PHASES`) | 426.20 s | **341.94 s** | **0.802x** |
| — oversize scan / retained scan / replay | 99.09 / 197.04 / 125.54 s | **82.12 / 132.42 / 123.10 s** | 0.829 / **0.672** / 0.981 |
| — `order_s` (Wires) | 20,362.62 | **10,496.44** | **0.515x** |
| Run session (`RANGE_FRAG_RUN`) | 303.93 s | **283.25 s** | 0.932x |
| — Run `order_s` / `expand_s` | 4,338.13 / 5,111.77 | **2,354.65** / 5,388.94 | **0.543x** / 1.054x |
| Wires+Run session (`wires_s+run_s`) | 748.25 s | **642.47 s** | **0.859x (-14.1%)** |
| `RANGE_FRAG_SESSION_PHASES` wall | 844.61 s | **735.65 s** | **0.871x (-12.9%)** |
| assemble (`RANGE_FRAG_ASSEMBLE_PHASES`) | 45.09 s | 44.34 s | 0.983x |

10 GB loadavg before→after: base `44.13/48.95/34.88` → `23.58/86.17/82.90`;
candidate `22.34/84.87/82.50` → `23.54/87.76/96.22` (shared host, no sampling
of peak; both arms saw elevated 5/15-min load). 10 GB scratch bytes were
**33,710,056,918 → 33,710,056,876 B** (no artifact/disk-shape change; only log
differences), and output bytes are the exact pin 7,780,454,408 B.

Ordinary default 1 GB's helper Wires stage improved (**47.76 → 43.88 s,
0.919x; `order_s` 1,106.85 → 969.79, 0.876x; retained scan 28.49 → 24.54 s,
0.862x; session wall 58.15 → 56.01 s, 0.963x**) while whole-command user+sys
CPU was higher (4,058.6 → 4,205.3 s) and wall only 2.4% lower; that command is
dominated by prep/Route/vocab variance and ran under rising load, so it is
reported as a measured observation, not a Wires+Run speedup claim. 100 MB
ordinary default helper Wires improved 12.17 → 11.27 s (0.926x; order 40.47 →
28.83 s, 0.712x; retained scan 5.15 → 4.33 s, 0.840x).

## 4. Exactness and validation

- **Canonical pins**: 100 MB `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  / 91,598,584 B; 1 GB `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
  / 846,903,896 B; 10 GB `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`
  / 7,780,454,408 B. External `cmp_rc=0` against the certified references on
  all three ordinary-default candidate runs and on all full-arm runs.
- **W62 single-order/one-expansion gates**: 100 MB pipeline16, 1 GB
  pipeline160, 1 GB pipeline256 all `SINGLE_ORDER_PHASE_W62_GATE_PASS` with
  `baseline_artifacts=identical` (`order_calls == plan jobs`,
  `expand_rows == raw_total`, `position_reads=0`, `ownership=1`,
  `closed_runs == Wires runs`, zero spool/carry leftovers). 100 MB
  `ONE_EXPANSION_VERIFY_WIRES=1` arm reports `VERIFY_WIRES_EXACT=1 ranges=16
  source=job_pipeline` and the same pin.
- **Artifact parity (base vs candidate, byte-identical)**:
  session 100 MB **84/84**, session 1 GB **804/804**; ordinary default 100 MB
  **84/84**, 1 GB **714/714**, 10 GB **2,564/2,564**
  (plan/ranges/fragments/chi/tail/wires/carries/state m1-direct ckpt+dir).
  Logs: `logs/artifact-parity-*.log`.
- **Journal/resume/refusals**: `xsa/tests/range_fragment.py` PASS on 100 MB
  (16 groups) and 1 GB (142 groups), exact pins, plan/Wires/groups/chi/
  writer-mode/journal/group-log refusals, validated resume.
- **Other gates**: `DEFAULT_FAST_STACK_GUARD_PASS`; helper
  `BOUNDARY_SELFTEST_PASS cases=2 fragments=237`; W49
  `WIRES_RUN_TEST_PASS`; `ONE_EXPANSION_TEST_PASS cases=5 failures=0`.
- **Geometry/contract invariants**: `RANGE_FRAG_PLAN`, `RANGE_FRAG_JOB_PIPELINE`,
  `RANGE_FRAG_OVERLAP_PHASES`, `ONE_EXPANSION_GRID` counters, tiles, pool caps,
  credits, plans, ranges and `state/m1-direct.*` are identical between base and
  candidate at fixed geometry. No new flag/env/alternate builder; no artifact
  or scratch file shape change.

## 5. 100 GB projection (honest, no 100 GB run)

W92 full 100 GB default baseline: wall **8,549 s** (budget 6,606 s, gap
1,943 s); Wires+Run session **4,271.662 s**, stream wall **4,121.631 s**;
`order_s` **249,645.6**, `grid_s` **161,580.1**, `expand_s` **621,417.3**
(`pipe_block` 360,119.3, active 261,298.0), `sink_s` **107,388.4**,
`total_cpu_s` **588,691.8**, `avg_cores` 142.83 at 256 lanes.

Measured 1 GB job-pipeline ratios (closest geometry to the 100 GB
all-oversize default) give:

| stage | 1 GB 160 ratio | 1 GB 256 ratio | 100 GB projected thread-s / wall |
|---|---:|---:|---|
| `order_s` | 0.597x | 0.551x | 137.5–149.8 k (save ~100–112 k) |
| `grid_s` | 1.059x (noise; counters equal) | 1.101x (noise; counters equal) | 161.6 k (unchanged) |
| `expand_s` active | 0.639x | 0.692x | 167–181 k (save ~80–94 k) |
| tile_plan | ~1.0x | ~1.0x | 5.4 k |
| Wires+Run stream wall | 0.835x | 0.882x | **3.57–3.77 ks** (save ~0.50–0.70 ks) |
| full ordinary default | — | — | **7.84–8.04 ks** (1.19–1.22x budget; gap 1.24–1.44 ks) |

The projection assumes the 1 GB wall ratios transfer; it does not assume any
reduction in the per-range coordinator/child sink chain (`sink_s`/`child_cpu`),
which our changes do not touch and which becomes more visible at 256 lanes
(`pipe_block` rose 759→1,106 thread-s while `expand_s` active fell 31%). At
100 GB the sink/child chain may cap the wall below the measured 1 GB stream
ratio, so **0.88x is the conservative central estimate and 0.835x the
optimistic one**. One-day is **not** unlocked; remaining ~1.2–1.4 ks and the
next seams are recorded below. No 100 GB launch and no Pile claim follows from
this lane.

## 6. Residual risks / next steps

1. **No 100 GB run** (lane instruction); 100 GB statements are projections
   from exact 100 MB / 1 GB / 10 GB measurements. The 1 GB 256-lane arm is the
   geometry proxy for the 100 GB all-oversize job pipeline, but the 100 GB
   host/working set (117 GB vocab, 100 GB raw) is larger than any measured
   fixture; the order latency reduction from batching could transfer better or
   worse than at 1 GB.
2. **Shared-host load**: recorded loadavg varied from ~6 to ~108 during this
   lane (other users/lanes active); 10 GB ran under elevated 5/15-min load and
   ordinary-default 1 GB under rising load. Pins, counters, artifacts and
   deterministic stage counters are exact; wall/CPU ratios are observations,
   not controlled speedups. The 1 GB 256-lane pair is the cleanest large pair
   (both arms started under the same elevated load).
3. **Bounded per-lane span cache**: `exact_sort_k12` uses a thread-local cache
   capped at 8,192 entries (≈160 KiB per ordering lane; ≈41 MiB at 256 lanes
   worst case), transient and not charged in `emit_arrays`. Runs larger than
   the cap (observed max ~0.84 M elements in 1 GB data) use the unchanged
   live-span exact comparator. This is O(1) per lane, not corpus-proportional;
   a future review may prefer charging it in the lane accounting or replacing
   large-run handling with a memory-bounded radix continuation.
4. **`grid_s` unchanged**: GridAccum still recomputes group comparisons/seams
   (165.8 M cmp fallbacks / 137.8 M seam fallbacks at 1 GB) and is now the
   largest projected Wires+Run compute item at 100 GB (~161.6 k thread-s).
   A cross-stage key-group marker or batched grid group scan is the next
   bounded compute seam.
5. **Sink/child chain** is untouched: `sink_s`/`child_cpu` and the
   per-range coordinator tee/child pipes are unchanged; at 256 lanes
   `pipe_block` increased as producers outran the chain, so further Wires+Run
   wall gains need the child-consumer/tee structure or more active ranges, not
   only order/expand compute.
6. Ordinary default 1 GB's whole-command user+sys CPU was 3.6% higher with
   load increasing (the helper Wires stage itself improved); prep/Route/vocab
   variance dominates that shape and should not be attributed to W105.

## 7. Receipt contents

- `README.md` (this file), `commands.txt`, `metrics/metrics.json`,
  `metrics/metrics-summary.txt`, `identity/` (versions, binary SHA-256,
  source diff), `logs/` (paired session/full/default stage logs, time/load,
  pins/cmp, artifact parity, profile summary, validation gates), `scripts/`
  (`run_session.sh`, `run_full_arm.sh`, `run_default.sh`, `run_10g_pair.sh`,
  `artifact_parity.py`, `build_metrics.py`, `verify_w105.py`).
