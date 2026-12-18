# W27: Route occupancy/work reduction at scale (parallel/lookahead gated paths)

Base: main `f0954e2746905de664e61c36094975d0258f2a4c` (W26). Isolated worktree
only; no push/merge; no Emender/Tier-2/Architecture-B edits. Default build and
default output path, pins, journal v4, chi-only writer, tail-v2 and the accepted
M5/W26 artifacts are unchanged. All new work is behind the existing private
compile gates: `XSA_BUILD_PARALLEL_ROUTE_REFINE=1` (`-DPFP_PARALLEL_ROUTE_REFINE`)
and `XSA_BUILD_PAGED_ROUTE_DIRECTORY=1` (`-DPFP_PAGED_ROUTE_DIRECTORY`). No new
gate, default geometry, control name, serial-tail path or unbounded state was
added.

## 1. Problem and what changed

W26 measured a 100 GB 1 GiB plan-only arm at **8,047 s** (Route 7,720.5 s;
refine 7,155.0 s = decode 3,201.7 + encode 3,947.9; average 25.03 of 64 cores).
The Route refinement wall was dominated by repeated per-posting `word(rank)`
lookups, per-lane static loops that did not overlap independent memory latency,
and encode batches capped at `pool` jobs so a heavy stripe serialised the other
lanes' splits into successive batches. W27 reduces that work while keeping
bands, depths, postings, offsets, plan bytes, pins and deterministic counters
exact.

| Change | Where | Effect / bound |
|---|---|---|
| Fixed 32-posting per-lane decode batch (`REFINE_SPAN_BATCH=32`) + staged span resolution (`spans`: ordinal → phrase id → offsets; separate `after_heads`) | `finite_route64.hpp` (`decode_span_batch`, `resolve_spans`, gated refine loops), `raw_rank_view64.hpp` (`span`/`spans`/`after_heads`, gated) | Overlaps the independent dependent-lookup chains instead of serialising one posting at a time. Never returns `successor` in refinement (exact `p,len`). Batch is a compile-time constant independent of pool/credit/window. |
| Use batched spans in wave classify, lookahead classify, lookahead extra/stop decode, and encode; hoist digit pointer/`avail` scans; merge lookahead `d1` with the first digit compare | `finite_route64.hpp` gated refine loops | Same tokens visited in the same passes/order; exact work counters (`refined_offsets`, `census_bytes`, `posting_extent/peak`, page loads/evictions) unchanged. |
| Split-major encode jobs and one byte-credit-bounded dynamic region for the whole window (removed the `pool`-job batch cap) | `finite_route64.hpp` wave + lookahead encode loops | Removes the barrier that serialised lane-major 64-job batches; encoder allocation stays bounded by the existing byte-credit `cap` (`credit_peak` reported). |
| Parallel witness sampling across lanes with the same deterministic mode/tie selection | `finite_route64.hpp` lookahead | Removes serial per-lane `first_posting_rel` loop. |
| Per-leading-byte root band range lookup (256-entry index) under `-DPFP_PARALLEL_ROUTE_REFINE` | `finite_route64.hpp` root encode | Avoids a full `bands` lower_bound per root posting; exact band selection (default path keeps original full lower_bound). Root encode modestly faster (g1G 26.18→25.16 s). |
| Tightened W25 wave/lookahead construction work credit: window stops when accumulated children vector **capacity** exceeds `max_children` (deterministic, identical flat/paged); declared child band/layout storage is `3*max_children` (window + one trailing parent) instead of `CONS_WAVE_WINDOW*max_children` | `paged_construction_route.hpp` `cons_work_required`, `finite_route64.hpp` both window loops | `work_required` 25,364,976→12,109,056 B (-52.3% at team 64/max_children 513); bounded floor 28,304,064→15,048,144 B (-46.8%); peak route floor 28,313,792→15,057,872 B. Windows/max_window unchanged on measured rungs (budget not reached). |
| Small core-Lean invariant for the window child-credit arithmetic (no Mathlib/sorry/new axioms) | `lean/PagedRouteDirectory.lean` | `wave_window_children_le_credit` / `wave_window_child_credit_admits` (omega). |

No Route band boundary, layout placement, posting bitstream, plan byte, job or
range count, capacity arm policy, journal field, writer mode or tail contract
changed.

## 2. Identity and build

Gated build (`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1`) from clean
worktree at main `f0954e27`, target `/tmp/w27-target-opt`, 4:01.50 wall, max
RSS 3,228,920 KiB:

- `xsa` SHA-256 `1d04aa3f7094dd343175360a1d785dbc34e2df666b28aac5f2082459dd406b05`
- bundle `247450338ea4e8071eaf4e7623d7ffd9036d0481eab3f72abcbffeb2ab8e4a9d`
- default no-gate build target `/tmp/w27-target-default`, `xsa` SHA-256
  `aa95c7937f24b219ac2062226442a36711ae2f1ce6f6ee48eda6ba6ae2803b2c`
  (3:23.84 wall) used for compile-gate-off/default-pin checks.

`identity/` holds version JSON/txt, binary hashes, both build logs/times, and
`source.sha256` holds the five changed files. The paired pre-change base build
(`/tmp/w27-target-base`, same four gates, main `f0954e27`) is recorded for the
ladder comparison.

## 3. Exact parity and validation

All gates ran on the final gated binary with the final default binary for the
default-compile arms:

- `paged_parallel_construction_gate.py`: **PASS arms=28 checks=27**, 100 MB plan
  SHA `c2811632...`, directory digest `a2a209472ef249d1`, construction
  `output_digest`/`order_digest` unchanged, `work=3184128`, default compile gate
  ignores every runtime gate (`tests/paged-*`).
- `parallel_route_refine.py`: **PASS arms=15 checks=14**, plan SHA `c2811632...`.
- `route_lookahead.py`: **PASS checks=27 synthetic=6**, all six synthetic
  adversaries (long unary, near-unary, finite ties, END terminals, word/width
  and stripe crossings) exact against the serial one-digit oracle.
- Unit tests: `PAGED_PARALLEL_TEST_PASS checks=ok failures=0` (adds
  `test_window_child_credit`, checking the tightened `3*max_children` coefficient
  and work-credit formula for wave and lookahead caps),
  `PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6 checks=ok failures=0`.
- Lean: `lake build PagedRouteDirectory` passes; new theorems depend only on
  `[propext, Classical.choice, Quot.sound]`; `wave_link_area_fits` /
  `wave_frontier_peak_le_capacity` remain axiom-free.
- **100 MB full pin**: gated, gate on (groups 16, workers/lanes 16, target
  1,000,000, grant/cap 200 MiB) via `range_fragment.py` (fresh build + 28
  journal/carry/plan/wires/group refusal checks): exact index
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` (91,598,584 B).
  Default no-gate binary with all four runtime gate envs set also gives exact
  `ee8d83b1...` and **0** `PFP_ROUTE_*` gated lines
  (`tests/default-100m-*`).
- **1 GB full pin**: gated, gate on (groups 142, workers 64, lanes 16, target
  10,000,006, grant/cap 1 GiB, correct 1 GB map
  `.../rolling-build-1g-U4MRhu/in/map`): exact index
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` (846,903,896 B,
  142 ranges), one Route build; `range_fragment.py --reuse` passes index,
  contexts (`SIDEBAND_TIME`/`text_at_calls=0`), journal v4, chi-only, tail-v2 and
  refusal/resume checks (`full-1g/`).
- **10 GB plan-only 1/4 GiB** (`pfp_plan_ladder.py`, 512 groups, 64
  workers/lanes, target 100,000,000, CPUs 64-127, taskset):
  - 1 GiB base and final plan SHA **`cf97a5b064fc14acf190ecc78f83a1e00a28e502b483488308e311becd12c22f`**
  - 4 GiB base and final plan SHA **`ac0f172316b9b6d4f89a03c6bf2008152bb587fb1e21f1efc98340fec7c9d6ec`**
  - Every logical `PFP_RADIX`/`PFP_RADIX_PHASES`/`RANGE_FRAG_PLAN`/
    `RANGE_NATIVE_*` field, `refined_offsets`, `census_bytes`, posting
    extent/peak, `windows/max_window/splits/jobs/extent_reserve_peak`, page
    loads/evictions, output/order/directory digests are identical between base
    and final. Only work/timing/credit accounting fields change.
- No 100 GB arm was launched: W26 measured 8,047 s (2:14:07) for that arm and
  the remaining turn budget did not permit a fresh 2h+ run. Therefore no 100 GB
  plan SHA `dfdc4285...` claim, no 100 GB full build and no one-day/Pile timing
  claim is made here.

## 4. 10 GB ladder measurements (base vs final, same geometry/CPUs)

Rows are consecutive `pfp_plan_ladder.py` runs with the paired base and final
gated binaries (separate fresh work dirs, host load recorded in
`ladder-10g-*/result.json`; load was shared/fluctuating, so these are honest
paired observations, not a controlled speedup claim). Full columns in
`metrics.tsv`.

| arm | wall s | Route wall s | Route CPU s | avg cores Route | refine s | decode s | encode s | root encode s | root census s | plan s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| base 1 GiB | 243.40 | 187.81 | 6,049.02 | 32.21 | 142.47 | 66.94 | 75.23 | 26.18 | 3.12 | 29.34 |
| **final 1 GiB** | **166.68** | **110.41** | **4,026.31** | **36.47** | **65.86** | **30.96** | **33.53** | **25.16** | **2.93** | **29.45** |
| base 4 GiB | 144.99 | 81.90 | 2,883.04 | 35.20 | 38.65 | 20.39 | 18.20 | 21.95 | 3.64 | 36.87 |
| **final 4 GiB** | **131.37** | **67.28** | **2,468.86** | **36.70** | **26.50** | **12.35** | **13.92** | **21.25** | **3.31** | **37.71** |

| arm | posting peak B | page loads / evictions (construction) | directory loads / evictions | work credit B | bounded floor B | peak route floor B | max RSS KiB | Pss_Anon / Pss_File KiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| base 1 GiB | 14,452,883,936 | 93 / 108 | 80 / 72 | 25,364,976 | 28,304,064 | 28,313,792 | 22,549,092 | 272,180 / 22,404,370 |
| **final 1 GiB** | **14,452,883,936** | **93 / 108** | **80 / 72** | **12,109,056** | **15,048,144** | **15,057,872** | **22,554,556** | **272,176 / 22,404,238** |
| base 4 GiB | 12,516,492,152 | 3 / 1 | 5 / 0 | 25,364,976 | 28,304,064 | 28,305,664 | 22,424,920 | 127,664 / 22,404,377 |
| **final 4 GiB** | **12,516,492,152** | **3 / 1** | **5 / 0** | **12,109,056** | **15,048,144** | **15,049,744** | **22,426,560** | **127,664 / 22,404,240** |

Key observations (honest):

- **Refine work/wall falls**: 1 GiB refine 142.5→65.9 s (2.16×), decode
  66.9→31.0 s, encode 75.2→33.5 s, Route wall 187.8→110.4 s; 4 GiB refine
  38.6→26.5 s, Route wall 81.9→67.3 s. Route CPU falls 33% (1 GiB) / 14%
  (4 GiB); average cores during Route rise 32.2→36.5 / 35.2→36.7.
- **Exact logical output is byte/counter identical**: plan SHAs, bands, depths,
  splits/jobs, windows, posting extent/peak, page load/eviction counts,
  directory digests and Route phase counters are unchanged.
- **Construction floor is tightened 46.8%** (28.30→15.05 MB) and work credit
  52.3% (25.36→12.11 MB) at team 64/max_children 513; at the 100 MB team 16
  gate work falls 6,590,448→3,184,128 B and bounded floor 7,358,784→3,952,464 B
  (route-floor peak 3,953,360 B; exact values in gate summary). Window boundaries (`windows=29/6`,
  `max_window=8`) did not change on these rungs because the adaptive child
  budget was not reached.
- **Encoder credit peak rises** at 1 GiB from 19.59 MB to 106.44 MB because one
  dynamic batch now covers the window's splits/lanes; it is bounded by the
  declared `cap` (1.049 GB) and remains far below grant. At 4 GiB it is
  unchanged (18.53 MB). This is a memory-throughput trade, not an unbounded
  allocation.
- **Root encode** improves modestly (26.18→25.16 s at 1 GiB; 21.95→21.25 s at
  4 GiB); the plan phase is unchanged (~29.4 / ~37.7 s), so a larger remaining
  share is outside Route.
- **Posting peaks/page I/O are unchanged**. W25's 10 GB 1 GiB paged
  construction 93 loads / 108 evictions and directory 80 loads / 72 evictions
  were not reduced by W27; that remains the W25 follow-up (page-locality/layout
  ordering, not a work-credit issue).
- 100 MB/1 GB full runs are exact; no 10 GB full product run was repeated
  (plan-only ladder and Route evidence only).

## 5. Files changed

- `xsa/runtime/rolling/raw_rank_view64.hpp`: gated `WordSpan` and
  `span`/`spans`/`after_heads` span-only lookup helpers (no successor column).
- `xsa/runtime/rolling/finite_route64.hpp`: fixed 32-posting decode batches +
  staged span resolution in gated wave/lookahead classify/stop/encode loops;
  hoisted digit scans; split-major/credit-bounded encode batching; parallel
  witness sampling; adaptive deterministic window child-capacity budget; gated
  per-leading-byte root band index; tightened wave window work-credit ceiling.
- `xsa/runtime/rolling/paged_construction_route.hpp`: `cons_work_required`
  bounds wave/lookahead child storage by `3*max_children` (with the window
  stopping at the `max_children` child-capacity budget).
- `xsa/tests/paged_parallel_construction_test.cpp`: `test_window_child_credit`
  pinning the new work-credit coefficient/formula for wave and lookahead caps.
- `lean/PagedRouteDirectory.lean`: two core-Lean window child-credit invariants.
- this receipt (`README.md`, `commands.txt`, `metrics.tsv`, `source.sha256`,
  `identity/`, `tests/`, `ladder-10g-base/`, `ladder-10g-final/`, `full-100m/`,
  `full-1g/`, `lean/`, `scripts/`).

## 6. Remaining gaps / blockers

1. **No 100 GB run.** W27 measured 10 GB only; W26's 100 GB plan-only 8,047 s
   remains the latest 100 GB Route evidence. A 100 GB 1 GiB plan-only rerun is
   needed to measure the actual multi-x speedup and `dfdc4285...` parity; the
   one-day Pile wall remains blocked by Route/Wires/replay and not claimed here.
2. **Encode batch credit peak.** The whole-window dynamic batch raises
   `credit_peak` at 1 GiB to ~106 MB (bounded by configured credit). A tighter
   per-thread encoder reuse or split-chunk scheduling could retain load balance
   with a lower declared peak.
3. **Adaptive window child-budget path not exercised by measured rungs.**
   Measured windows never exceeded `max_children` cumulative child capacity, so
   the tightened bound's window-splitting branch is validated by the formula
   unit test/Lean and by gate parity but not by a high-fanout rung. A synthetic
   high-fanout Route test should pin windows/max_window/extent placement under
   the new budget.
4. **Page-window thrash unchanged.** 10 GB 1 GiB construction still has 93
   loads / 108 evictions (8-page LRU) and directory 80 loads / 72 evictions.
   Lexical leaf/page locality or a larger default construction window remains
   the next occupancy/IO lever (with its own credit trade-off).
5. **Root census/encode/plan still flat** and now ~25 s + 3 s at 10 GB; root
   band/index tables are still transient flat vectors. The per-leading-byte
   index is a small win, not a redesign.
6. **Root `refine` still uses serial DFS fallbacks** and the gated serial
   `refine_paged` path is unchanged; only wave/lookahead get batching. No new
   one-day or Pile performance claim is made.
