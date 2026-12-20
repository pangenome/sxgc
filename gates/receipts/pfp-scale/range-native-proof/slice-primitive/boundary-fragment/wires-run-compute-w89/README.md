# W89 — Wires+Run compute/occupancy reduction after W81/W82

Base: `main` `f02623c3043590e3d18eff7c49ca30b0499192ab` ("docs: dispatch W87-W90
programming lanes"), which carries W81/W82 plus W84 direct m1 streaming and W86.
Isolated worktree; one writer; **no push/merge**; no Emender/Tier1/Tier2 edits;
**no new flag, gate, env switch or alternate builder**; ordinary default build
and default Wires+Run path only. No 10 GB / 100 GB full run and no 1 GB/100 MB
retained full-100 GB arm was launched. All arms were `taskset -c 0-255 nice -n
10` with host load recorded before/after; timings are shared-host observations,
pins/artifacts/counters/refusals are deterministic.

## 0. Result in one paragraph

The default job-pipeline Wires+Run path was profiled at 100 MB/1 GB and reduced
by four bounded exact changes inside the existing single path: (1) **per-slot
fast key metadata** (`rest=min(key.len-known,16)` + terminal in the unused
`Slot.code` bits above the packed value when `payload <= 50`, bits 56..63 still
the W62 symbol cache) used by `GridAccum` and `expand` to settle equal-key
grouping and consecutive-key LCP without re-resolving the 4-random-load word
span when the first 16 bytes decide it (falling back to the live spans for
deeper shared prefixes or invalid prefix shapes); (2) **offset singleton symbol
hoist** (for an offset descriptor the predecessor byte lies inside the word
type, so every occurrence in the head interval has the same symbol; the order
pass's cached byte is used directly, else resolved once per interval); (3)
**order span without the psi column** (`View::word_for_span` derives terminal
from the unique PFP terminal dictionary type, removing one random 8-byte column
load per descriptor span); and (4) **occupancy/coupling**: active range slots
16 -> **32** (matching the ~33 ranges the bounded lane slot pool can hold at
production scale), and the two row-consumer child pipes are grown from 64 KiB
to a bounded **512 KiB** (`2 * 512 KiB * 32 ranges = 32 MiB` kernel bound,
failure leaves the kernel default). A `check(bool,const char*)` overload removes
per-row `std::string` temporary construction in hot checks. Measured on the
matched 1 GB official pairs the job pipeline stream wall fell to **0.748x**
(160 lanes) and **0.812x** (256 lanes) of base `f02623c3`, `grid_s` to
**0.498x/0.527x**, and total stream CPU to **0.857x/0.934x**; the 100 MB direct
pair stream wall **0.767x**, total CPU **0.718x**, `grid_s` **0.492x**,
expansion active **0.711x**. Session ablations at 1 GB measured stream wall
**0.721-0.758x**, total CPU **0.693-0.746x**, `grid_s` **0.439-0.491x** and
active expansion **0.497-0.540x**. All exact pins are unchanged: 100 MB
`ee8d83b1…`/91,598,584 B (16 and 128 groups, pipeline/retained/verify-wires) and
1 GB `5aa10bac…`/846,903,896 B (142 retained, 160 and 256 pipeline). Base-vs-final
per-range artifacts are byte-identical on all 8 arms (**5,054/5,054 artifacts**),
W62 gates pass 4/4 with `baseline_artifacts=identical`, journals/refusals pass,
W49 unit, helper selftest and fast-stack guard pass. Honest 100 GB projection:
Wires+Run **~3.6-4.9 ks** (0.62-0.85x W82 5,821 s; conservative official-pair
scenario 4.9 ks, session-scaled 3.6 ks), full ordinary default **~8.9-10.2 ks**
(1.34-1.55x the 6,606 s one-day budget; W82 11,102 s = 1.68x). One-day remains
blocked.

## 1. Profile at 100 MB / 1 GB and remaining balance

Stage split is the sum of thread-wall timers from `RANGE_FRAG_JOB_PIPELINE`
(`expand_active = expand_s - pipe_block_s`; `sink_s` includes coordinator
`drain_wait`). Base = clean `main` `f02623c3` (binary `/tmp/w89/xsa-base`,
bundle `01403902…`), final = this lane (binary `a35c8e74…`, bundle `f3baf79e…`).

### 1.1 Official 100 MB pipeline16 direct pair (base load 134->107, final 107->91)

| stage | base 100 MB | final 100 MB | ratio |
|---|---:|---:|---:|
| order_s | 43.87 | 38.90 | 0.887 |
| grid_s | 47.21 | 23.23 | **0.492** |
| tile_plan_s | 0.035 | 0.033 | 0.94 |
| expand_active_s | 64.94 | 46.19 | **0.711** |
| sink_s (incl drain_wait) | 80.75 | 62.19 | 0.770 |
| pipe_block_s | 15.81 | 16.01 | 1.01 |
| drain_wait_s | 49.11 | 38.71 | 0.788 |
| stream_wall_s | 15.19 | 11.65 | **0.767** |
| total_cpu_s | 198.17 | 142.31 | **0.718** |
| avg_cores | 13.05 | 12.21 | 0.936 |
| GNU wall / maxRSS KiB | 19.56 s / 2,067,192 | 15.68 s / 2,119,596 | 0.80 / 1.025 |
| tiles / pool peak | 11,716 / 47,343,337 | 11,716 / 46,937,437 | unchanged / 0.991 |

### 1.2 Official 1 GB pipeline pairs

| stage | base 160 | final 160 | ratio | base 256 | final 256 | ratio |
|---|---:|---:|---:|---:|---:|---:|
| load before->after | 92.9->106.1 | 106.1->121.3 | | 121.3->140.2 | 140.2->144.5 | |
| order_s | 1,586.5 | 1,696.9 | 1.070 | 1,566.6 | 1,815.3 | 1.159 |
| grid_s | 1,328.1 | 661.1 | **0.498** | 1,291.4 | 680.3 | **0.527** |
| expand_active_s | 1,672.0 | 1,558.8 | 0.932 | 1,512.3 | 1,592.4 | 1.053 |
| sink_s (incl drain_wait) | 403.6 | 486.0 | 1.204 | 357.9 | 581.1 | 1.624 |
| pipe_block_s | 2,280.1 | 799.9 | 0.351 | 3,290.4 | 858.9 | 0.261 |
| drain_wait_s | 36.4 | 151.5 | 4.16 | 17.1 | 230.4 | 13.45 |
| stream_wall_s | 37.07 | 27.75 | **0.748** | 32.90 | 26.72 | **0.812** |
| total_cpu_s | 5,085.6 | 4,359.2 | **0.857** | 4,779.6 | 4,463.4 | **0.934** |
| avg_cores | 137.18 | 157.11 | 1.145 | 145.28 | 167.03 | 1.150 |
| GNU wall / maxRSS KiB | 75 s / 11,187,268 | 65 s / 11,891,352 | 0.87 / 1.063 | 120 s / 13,813,592 | 115 s / 14,423,108 | 0.96 / 1.044 |
| active_range_cap | 16 | 32 | 2.0 | 16 | 32 | 2.0 |
| expand_threads | 160 | 160 | 1.0 | 256 | 256 | 1.0 |
| tiles / pool peak | 115,124 / 189,976,333 | 115,124 / 188,436,921 | 1.0 / 0.992 | 116,051 / 305,972,717 | 116,051 / 303,950,376 | 1.0 / 0.993 |

Order/sink/`drain_wait` ratios in the official 1 GB pairs are contended
observations: the final runs started at higher load, and faster expansion moved
time from expansion `pipe_block_s` into coordinator `sink_s`/`drain_wait_s`.
The deterministic reductions are `grid_s` (~0.50x) and expansion active work
(see session ablation); `tiles`, `jobs`, `order_desc`, `expand_rows`, pool cap
and all grid semantic counters are unchanged.

### 1.3 Session ablation (same helper/session harness, no pin gate)

| pair | load before->after | stream wall | total CPU | grid | expand active | order | sink |
|---|---|---|---:|---:|---:|---:|---:|
| 100 MB base -> C64 (fastkey+hoist) | 66->52 / 52->44 | 0.754 | 0.759 | 0.534 | 0.550 | 1.038 | 0.709 |
| 100 MB base -> CD64 (+word_for_span) | 66->52 / 44->39 | **0.716** | 0.730 | 0.526 | **0.526** | 0.954 | 0.689 |
| 100 MB base -> E32 (+pipe, slot32) | 66->52 / 39->37 | 0.731 | 0.761 | 0.560 | 0.576 | 1.010 | 0.707 |
| 1 GB base -> f32 (slot32, no pipe) | 98->102 / 33->137 | 0.758 | 0.746 | 0.491 | 0.540 | 0.992 | 1.386 |
| 1 GB base -> e32 (slot32, 512 KiB pipe) | 98->102 / 133->138 | **0.721** | **0.693** | **0.439** | **0.497** | 0.884 | 1.360 |
| 1 GB slot16 -> slot32 A-only pair (high load 218->236 / 236->219) | | 0.549 | 0.940 | 0.825 | 0.556 | 0.912 | 0.714 |

The high-load A-only pair showed `avg_cores` 93.5 -> 160.0 with slot32 and the
same 160 expansion threads; raising the cap to 64 was tested (`pair4` dev logs)
and rejected because the bounded slot pool holds only ~33 ranges, so 64 slots
give only 34x4 = ~136 active expansion workers instead of 32x8 = 256 (at 256
lanes) and the reported `lane_occupancy` drops to 0.79. `lane_occupancy` as
printed includes `pipe_block_s` (the existing W62 formula); the honest active
occupancy excluding producer backpressure is in `metrics.json`
(`active_occupancy_excl_pipe_block`, ~0.67 at 100 MB and ~0.5 under session
load; W82's printed 1.000 has the same caveat).

Remaining balance: with fastkey the 1 GB session split is order ~1.2-1.4 ks
thread-s (largest single term, dominated by 3 serial random loads per descriptor:
ordinal -> parse id -> vocab offsets + text), grid ~0.5 ks, expansion active
~0.7 ks, coordinator sink ~0.5 ks, and the two single-threaded child consumers
(context child ~2.3-3.9 s per range at 1 GB: `read` ~1.5 s + `feed` ~0.83 s)
pace the emit side. The lane pool holds ~33 ranges (~435 jobs at 1 GB, ~678 at
100 GB); active range slots >32 cannot raise parallelism while the pool is the
bound, and rows from jobs not yet expanded keep slots retained.

## 2. Changes (source diff: 6 files, +158/-23)

* `xsa/runtime/rolling/finite_emit64.hpp`
  * `KEY_META_MAX_PAYLOAD=50`; `set_key_meta`/`slot_key_rest`/
    `slot_key_terminal`/`slot_key_diff`/`slot_cmp_known`/`slot_seam_known`
    using the unused `Slot.code` bits above `payload` (bits 56..63 remain the
    cached symbol byte; `Slot` stays 24 B and all pool/geometry counters are
    unchanged). `slot_cmp_known` returns exact full-key order or fallback 2
    when both spans extend past `known+16`; `slot_seam_known` returns exact
    seam LCP or false (live span path, preserving assertions).
  * `expand<MODE>(..., bool slot_symbols=false, bool slot_meta=false)`:
    lazily loads the key span only when the slot metadata cannot decide equal
    grouping/seam; offset singleton descriptors hoist the predecessor symbol
    (cached top byte when `slot_symbols`, else one `at_offset` per interval).
* `xsa/runtime/bit6/one_expansion_grid.hpp`
  * `order_cached` stores the fast key metadata on every descriptor when
    `key_meta_available(emit.payload)`.
  * `GridAccum(..., bool key_meta=false)` + lazy key span/seam in
    `process_job`; all counters and block/tie decisions are unchanged (only the
    exempt `span` work counter and timing fields change).
* `xsa/runtime/rolling/raw_rank_view64.hpp`
  * `View::word_for_span(r)`: in the PFP dictionary view terminal is
    `id==vocab.terminal` (the `from_parse` invariant `(id==tterm)==(j+1==m)`),
    so the planner/emitter span path no longer reads the random psi column;
    non-dictionary views keep `word(r)`.
* `xsa/runtime/rolling/finite_emit_refine.hpp`
  * `PlannerT::span` uses `word_for_span` when available (C++20 requires),
    else `word` (keeps `SuperbandView`/lab views unchanged).
* `xsa/runtime/pfp/job_order_pipeline.hpp`
  * active range slots `min(nlanes,K,16)` -> `min(nlanes,K,32)` (adaptive team
    unchanged: 16->16, 128/160/256 lanes stay 128/160/256 expansion threads;
    142 lanes 144->160 threads, 16 extra, no memory/slot geometry change);
  * passes `key_meta_available` to `GridAccum` and `expand`.
* `xsa/runtime/pfp/range_fragment.cpp`
  * `grow_row_pipe` (`F_SETPIPE_SZ 512 KiB`, failures ignored) on the two
    row-consumer child pipes in both default PipelineRangeEmitter and the full
    range emitter;
  * `check(bool,const char*)` overload beside the `std::string` overload to
    avoid constructing a temporary string in per-row/per-slot hot checks;
  * passes `key_meta_available` to the oversize/retained `GridAccum` sites.

## 3. Exact validation

| arm | geometry | pin / bytes | evidence |
|---|---|---|---|
| 100 MB pipeline16 | g16 w16 l16 target 1e6 grant/cap 256 MiB | `ee8d83b1…` / 91,598,584 | rc0; W62 gate PASS baseline identical; 83/83 artifacts equal; journal/refusals PASS |
| 100 MB pipeline16 journal | same, `range_fragment.py` fresh+resume+38 refusals | `ee8d83b1…` / 91,598,584 | PASS; 42 evidence stderr files |
| 100 MB verify-wires | same, `ONE_EXPANSION_VERIFY_WIRES=1` | `ee8d83b1…` / 91,598,584 | rc0; `VERIFY_WIRES_EXACT=1 ranges=16 source=job_pipeline`; W62 gate PASS |
| 100 MB ret16 | g16 w16 l16 target 1e6 grant/cap/fold 1 GiB | `ee8d83b1…` / 91,598,584 | rc0; 83/83 base artifacts equal |
| 100 MB ret128 | g128 w16 l16 target 1e6 grant/cap/fold 1 GiB | `ee8d83b1…` / 91,598,584 | rc0; 643/643 base artifacts equal |
| 1 GB pipeline160 | g160 w160 l160 target 904,789 grant/cap 64 MiB fold 1 GiB | `5aa10bac…` / 846,903,896 | rc0; W62 gate PASS baseline identical; 803/803 artifacts equal; direct m1 |
| 1 GB pipeline256 | g512 w256 l256 target 500,000 grant/cap 64 MiB fold 1 GiB | `5aa10bac…` / 846,903,896 | rc0; W62 gate PASS baseline identical; 2,563/2,563 artifacts equal; direct m1 |
| 1 GB ret142 | g142 w16 l16 target 1e6 grant/cap/fold 1 GiB | `5aa10bac…` / 846,903,896 | rc0; journal/refusals PASS (42 evidence files); 713/713 base artifacts equal |

- Artifact parity: base `f02623c3` vs final across 8 arm families,
  **5,054/5,054** plan/ranges/trailer/per-range fragment/chi/tail/wires/carry
  artifacts byte-identical (`metrics/parity.tsv`).
- Semantic counters: `RANGE_FRAG_JOB_PIPELINE` fields jobs/ranges/order_calls/
  order_desc/expand_rows/rows/tiles/pool_cap/boundary_probes/phase_jobs/
  phase_m11 and every non-timing `ONE_EXPANSION_GRID` counter are identical
  base-vs-final on 100 MB16, 1 GB160 and 1 GB256.
- Gates: `W62 gates 4/4 PASS baseline_artifacts=identical`; `VERIFY_WIRES_EXACT=1`;
  `W49 unit PASS`; `BOUNDARY_SELFTEST_PASS`; `DEFAULT_FAST_STACK_GUARD_PASS`.
- Journals: `xsa-range-fragment-v4`, `chi-only`, `xsa-range-tail-v2`, complete,
  all range scratch dirs empty, compact carries 8,336 B, no row/sideband/
  transport/runs/merge-tmp leftovers, contexts all have `SIDEBAND_TIME` and
  `text_at_calls=0`; only W84 `state/m1-direct.{dir,ckpt}` present.
- Identity: `source_sha256=ff5d75db57570d2466caeb6c59ae5f28c9efea9489b4e184d0a34d76c51f94d6`,
  bundle `f3baf79ee557cd792d183cb5b369c37d0c900d7ac597a2c4e7e24be8ab27272b`,
  binary SHA-256 `a35c8e748c9992b7fea6d8d91140b9198f5b5a47815d40d4db3057a0dcd4cada`,
  git `f02623c3` dirty=true (source changes only, receipt added after capture).

## 4. 100 GB projection (honest, no 100 GB/10 GB run)

Basis: W82 stage split (`order 250,784.5`, `grid 224,010.2`, `tile 5,674.0`,
`expand_active 278,397.6`, `sink_put 49,823.4`, `drain_wait 26,170.2`, `merge
9.2` s; total CPU 658,096.3 s; stream wall 5,685.2 s; avg cores 115.76), scaled
by the matched 1 GB pairs/session ablation. Two scenarios:

| scenario | order | grid | expand active | sink/drain | avg cores | stream wall | Wires+Run | full default | vs one-day 6,606 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative official-pair | 1.00x | 0.498x | 0.932x | 1.00x | 1.00x | 4,791 s | **4,927 s** | **10,208 s** | **1.545x** |
| session-scaled (C+D+E) | 0.94x | 0.498x | 0.550x | 0.95x | 1.145x | 3,439 s | **3,575 s** | **8,856 s** | **1.341x** |

Headline: Wires+Run **~3.6-4.9 ks** (0.62-0.85x W82 5,821 s, save ~0.9-2.2 ks);
full ordinary default **~8.9-10.2 ks** (1.34-1.55x budget; W82 11,102 s = 1.68x).
The projection ignores 100 GB host contention, page-cache/TLB pressure on the
117 GB vocab and 100 GB raw files (W82's order was ~2x its 1 GB-per-descriptor
cost), and assumes the 1 GB matched occupancy gain transfers; it is a directional
bound, not a gate claim. Route (W85) / prep (W90) / one-day remain blockers.

## 5. Residual risks / blockers

1. **No 10 GB / 100 GB run** (lane instruction; W91 10 GB and other lanes were
   active on the shared host). All scale claims are projections from exact
   100 MB / 1 GB arms.
2. **Shared-host load swings**: recorded load ranged ~17-236 during this lane
   (other lanes' 10 GB build/assembly active). Matched pairs and deterministic
   stage/counter reductions are the basis of the deltas; order/sink/avg-core
   ratios are contended observations and are reported with load.
3. **Fastkey assumes `payload <= 50`**; when false both `order_cached` and
   `GridAccum`/`expand` take the existing live-span path. `Slot` stays 24 B,
   pool capacity/geometry counters unchanged. The fallback path was not
   exercised by the production pins (payload at 100 MB/1 GB/100 GB is below
   the threshold; exact fallback behavior is code-identical to base).
4. **`word_for_span` terminal derivation** relies on the existing `from_parse`
   invariant `(id==tterm)==(j+1==m)`; all exact pins, W62 gates, verify-wires
   and artifact parity validate it on the three fixtures.
5. **Slot cap 32** is sized to the ~33 ranges the bounded lane slot pool holds
   at production scale; at 142 lanes the adaptive team is 5 -> 160 expansion
   threads (base 16x9=144, +16 threads, 12.5%) with unchanged lane slot memory.
   If the pool geometry changes, revisit the cap.
6. **512 KiB child pipe** adds a bounded 32 MiB kernel pipe buffer at 32 active
   ranges (unprivileged soft limit 64 MiB; failures silently leave the 64 KiB
   default). Measured neutral at 100 MB and ~2% CPU / lower drain_wait at 1 GB;
   it does not change artifacts or contracts.
7. **Remaining bottleneck**: order is now ~40% of the 1 GB session CPU (3 serial
   random loads per descriptor), and the single-threaded per-range children
   (context `read`+`feed` ~2.3-3.9 s per 1 GB range) pace emission with the pool
   limiting in-flight ranges to ~33. Route/prep/assembly and one-day wall remain.
8. **No Emender/Tier1/Tier2/Architecture-B/token-view changes**; no push/merge;
   W84 fragment direct-m1 staging removal is inherited from base `f02623c3`, so
   fragment bytes match the base arms (which already lack m1 staging) and
   non-fragment artifacts remain byte-identical across W84/W89.

## 6. Files, identity, reproduce

Changed source (6 files, +158/-23):
`xsa/runtime/rolling/finite_emit64.hpp`, `xsa/runtime/bit6/one_expansion_grid.hpp`,
`xsa/runtime/rolling/raw_rank_view64.hpp`, `xsa/runtime/rolling/finite_emit_refine.hpp`,
`xsa/runtime/pfp/job_order_pipeline.hpp`, `xsa/runtime/pfp/range_fragment.cpp`.

Receipt: `identity/` (build log/time, version.json, xsa/bundle/MANIFEST sha256,
git-head, source file sha256); `logs/` (official arms `base-*/final-*`,
`final-100m-pipe16-journal`, `final-100m-pipe16-verify`, matched pairs,
`w62-gates.log`, `verification.txt`, `ev-100m16/`, `ev-1g142/`, `w49-unit.log`,
`rf-selftest.log`, `fast-stack-guard.log`, `dev/` session ablations);
`metrics/` (`metrics.json`, `parity.tsv`, `metrics-summary.txt`);
`scripts/` (`verify_w89.py`, `build_metrics.py`).

Reproduce from the worktree:
```
python3 gates/receipts/.../wires-run-compute-w89/scripts/build_metrics.py
python3 gates/receipts/.../wires-run-compute-w89/scripts/verify_w89.py \
  --receipt gates/receipts/.../wires-run-compute-w89 \
  --workroot /mnt/nvme1n1/erikg/w89
```
Arms used `xsa build --pfp RAW --docs-map MAP --range-native-internal COLS
--range-native-work WORK --range-native-fragments ... --expected-sha/--size`
(base `/tmp/w89/xsa-base`, final `/tmp/w89/xsa-final`); journal/refusals arms
used `python3 xsa/tests/range_fragment.py <binary> ...` (logs include exact
commands). W62 gates: `logs/w62-gates.log`. W49 unit:
`g++ -std=c++17 -O2 -I xsa/runtime xsa/tests/wires_run_overlap_test.cpp`.
