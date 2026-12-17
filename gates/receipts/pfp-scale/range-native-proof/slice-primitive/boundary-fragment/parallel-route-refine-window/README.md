# W13: gated fixed allocation/encode/release window for parallel Route refinement

Base: main `9f6ea4228908f4ba9414cb737cd63a8e36e36051` (post-W10). Isolated
worktree only; no push/merge. No Emender/Tier-2 or Architecture-B edits.
Default build/runtime, public `xsa build` surface, default geometry, default
route and pins are unchanged.

## 1. Gate and scope

The prototype remains behind the W10 compile and runtime gates:

- Compile gate: `XSA_BUILD_PARALLEL_ROUTE_REFINE=1` adds
  `-DPFP_PARALLEL_ROUTE_REFINE` to the bundled stages (`build_tools.py`);
  `build.rs` records `cargo:rerun-if-env-changed=XSA_BUILD_PARALLEL_ROUTE_REFINE`.
  Default builds contain no parallel code path.
- Runtime gate: `PFP_PARALLEL_ROUTE_REFINE=1` (unset or `0` is the unchanged
  serial DFS path). Private controls: `PFP_ROUTE_POOL`, `PFP_ROUTE_CREDIT`,
  and the new optional `PFP_ROUTE_EXTENT_CREDIT`.
- All new output is additive stderr diagnostics:
  `PFP_ROUTE_PARALLEL` now also reports `window=`, `windows=`, `max_window=`,
  `extent_reserve_peak=`, `extent_credit=`; refusals use
  `PFP_ROUTE_REFINE_REFUSED kind=extent_credit required=... budget=...`.
  Existing `PFP_RADIX*`, `RANGE_NATIVE_*`, `RANGE_FRAG_*` fields are preserved.

## 2. Implemented algorithm

`Route::refine_parallel` in `xsa/runtime/rolling/finite_route64.hpp` keeps the
W10 wave-level independent-prefix algorithm, fixed task pool, byte credits,
lexical assembly and resident-memfd fallback, and replaces the per-wave
"allocate every child, encode, release every parent" sequence with a fixed
lexical window:

1. **Fixed window constant.** `PARALLEL_ROUTE_WINDOW = 8` wave nodes. It is a
   compile-time constant, not derived from `team`, `pool`, `PFP_ROUTE_CREDIT`
   or `PFP_ROUTE_EXTENT_CREDIT`, so window boundaries are independent of pool
   and credit and scratch extent placement is deterministic per input/geometry.
2. **Per-window classify/reduce.** Each lexical wave is processed in windows of
   at most 8 nodes (`w0, w0+8, ...`). Keep detection, classification and
   deterministic reduction run for the window; classification may sub-chunk
   inside the window only for the histogram credit, without allocating any
   destination extent. Chunking never changes window boundaries or the
   lexical `node -> child -> stripe` order.
3. **Per-window allocation.** Only the window's split destinations are placed
   first-fit through the existing `PostingSpace`, in fixed lexical
   `wave node -> child -> stripe` order, then `ftruncate`d and checked against
   `INT64_MAX` and the non-disjoint `other+wire<=2n` bound. `PostingSpace::place`
   now returns the placed layout length so the window reservation total is
   accumulated without recomputing `Layout::shape`.
4. **Declared extent-reservation credit.** The window's destination reservation
   (sum of placed split destination lengths, independent of free-hole reuse) is
   compared with `PFP_ROUTE_EXTENT_CREDIT` when set; over-budget refuses
   explicitly with `kind=extent_credit` before `ftruncate`. Invalid or zero
   values also refuse. Unset leaves `posting_cap` diagnostic-only semantics
   unchanged.
5. **Per-window encode.** Encoder jobs for the window's splits are ordered
   lane-major and run in fixed-pool batches capped by the same byte credit,
   selecting `PostingEncoder<BUF>`, `<8>` or `<1>` under the remaining budget.
   No unbounded fan-out or per-range encoder arrays exist.
6. **Per-window incremental release and collect.** Split parents of the window
   are released in fixed wave/window node, lane order after the window encode,
   then the file is trimmed. Leaves and heavy children are collected in lexical
   order before the next window starts. The second window can therefore reuse
   the first window's retired parent extents; the live frontier is bounded by
   the fixed window rather than the whole wave.
7. **Exact accounting and assembly.** All W10 counters/fields, lexical full-key
   leaf ordering, strict adjacent-order check, deterministic
   `PFP_RADIX_EXTEND`/`PFP_RADIX_NOTE` ordering and fallback/refusal paths are
   unchanged. The memory-floor `measure` now also accounts the accumulating
   `next_bands`/`next_layouts` arrays that overlap with window allocation.

## 3. Exact parity and pins

All parity runs use the gated binary with the runtime gate on; the same
binary's serial path (`PFP_PARALLEL_ROUTE_REFINE` unset) is the control. The
updated `xsa/tests/parallel_route_refine.py` passes 15 arms / 14 checks
(`tests/gate-summary.json`, `tests/parallel_route_refine.log`).

| Rung | Serial plan sha | Parallel plan sha | Logical Route fields | Full output pin |
|---|---|---|---|---|
| 100 MB plan-only, 200 MiB grant, 16 workers, target 1,000,000 | `c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7` | same for pool 1/2/4/8/16, credit 262,144, extent credit 1 GiB | identical; windows 13, max_window 8, extent_reserve_peak 14,086,032 B | 100 MB full container `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` (91,598,584 B, groups/workers/lanes 16, target 1,000,000, grant 200 MiB, parallel active; 43.06 s total wall, Route build 2.40 s, refine active) |
| 1 GB plan-only, 64 workers/lanes, 142 groups, target 10,000,006, 1 GiB grant | `f6c0f3bace88f575d7d7b2b48048a2242ec7a4edf6f035a970ccdd910085abc2` | identical (`cmp` OK) | identical (`w=12 buckets=28403 ranges=142 max_bucket=9852966 refined_offsets=290244080`); windows 11, max_window 8, extent_reserve_peak 136,698,144 B | 1 GB full container `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`, 846,903,896 B (groups 142, workers/lanes 64, target 10,000,006, grant 1 GiB, parallel active; 216 s total wall, Route build 7.88 s) |
| 10 GB plan-only 1 GiB/lane, 64 workers/lanes, target 100,000,000 | `cf97a5b064fc14acf190ecc78f83a1e00a28e502b483488308e311becd12c22f` (W4) | identical (`cmp` OK) | identical to W4/W10 for every logical `radix`/`route_phases`/`plan`/`capacity`/`plan_capacity` field | plan only |
| 10 GB plan-only 4 GiB/lane, 64 workers/lanes, target 100,000,000 | `ac0f172316b9b6d4f89a03c6bf2008152bb587fb1e21f1efc98340fec7c9d6ec` (W4) | identical (`cmp` OK) | identical to W4/W10 for every logical field | plan only |

Additional exactness checks:

- Standalone `finite_route64_test.cpp` compiled with the gate: pass
  (`PFP_POSTING_SPILL bytes=69627 limit=69632`, `tests/finite-route-standalone.out`).
- `finite_route64_multiword.py` pins `f421e0c3…` and `166c1583…` pass with
  the gate off and with the runtime gate on (`tests/multiword-*.log`).
- `plan_accounting.py` passes on both gated and default binaries with the same
  `jobs=137 ranges=16 final_bands=137 max_depth=13` and plan sha
  `84dab417…` (`tests/plan_accounting-*.log`).
- `build_pfp.py` passes on the gated binary (`tests/build_pfp.log`).
- `g++ -std=c++20 -O2 -fopenmp -DPFP_PARALLEL_ROUTE_REFINE -c` for
  `finite_route64.cpp` and `range_native.cpp` compile clean
  (`tests/compile-*.log`).
- `lake build RouteCapacity` / `lake env lean RouteCapacity.lean` pass; the
  new `windowCount_cover` / `windowCount_le_nodes` depend only on
  `[propext, Classical.choice, Quot.sound]`; no Mathlib/sorry/new axioms
  (`tests/lean-build.log`, `tests/lean-axioms.log`).

## 4. 10 GB plan-only measurements (1 GiB and 4 GiB per lane)

Same inputs/geometry as the W4 ladder (`pf-10gb.txt`, `pilemap100`, saved
`d10g` columns, 512 groups, 64 workers/lanes, target request 100,000,000,
fresh work under `/mnt/nvme1n1/erikg/w13/plan10g-window`). Raw `metrics.tsv`,
`result.json` and stage logs are in `ladder-10g-window/`.

| arm | wall s W4→W10→W13 | route wall s W4→W10→W13 | refine s W4→W10→W13 | decode s W4→W10→W13 | encode s W4→W10→W13 | refined offsets | posting extent/peak W4→W10→W13 | max RSS KiB W4→W10→W13 | sampled Pss_Anon KiB W4→W10→W13 | write bytes W4→W10→W13 | work du MB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 GiB/lane | 458.43 → 530.63 → 361.85 | 335.40 → 394.91 → 282.44 | 228.87 → 276.55 → 224.56 | 106.87 → 74.38 → 71.92 | 120.91 → 201.51 → 152.08 | 12,773,300,016 (same) | 14,174,441,152 → 21,464,075,616 → 14,352,657,104 (+1.3% vs W4; +51.4% W10) | 22,556,912 → 22,556,700 → 22,548,940 | 264,116 → 264,120 → 272,176 | 39,613,952,000 → 38,836,850,688 → 34,806,571,008 | 0.082 → 0.066 → 0.066 |
| 4 GiB/lane | 327.27 → 315.84 → 206.28 | 177.96 → 164.88 → 114.58 | 72.05 → 63.59 → 61.47 | 33.57 → 21.41 → 21.83 | 38.28 → 41.76 → 39.03 | 4,968,877,554 (same) | 11,885,175,976 → 14,660,864,168 → 12,481,681,240 (+5.0% vs W4; +23.4% W10) | 22,418,128 → 22,408,816 → 22,437,208 | 119,608 → 119,608 → 127,664 | 32,369,647,616 → 33,278,296,064 → 25,049,808,896 | 0.043 → 0.039 → 0.039 |

Window occupancy and host context:

- W13 window counters: 1 GiB `waves=107 max_wave=150 window=8 windows=134
  max_window=8 extent_reserve_peak=710,035,472 B credit_peak=3,311,872 B`;
  4 GiB `waves=20 max_wave=27 window=8 windows=23 max_window=8
  extent_reserve_peak=1,108,352,112 B credit_peak=2,120,704 B`. W10 credit
  peaks were 39,475,200 B (1 GiB) and 7,105,536 B (4 GiB); the smaller
  per-window split sets also reduce the classification/encode credit peak.
- W13 ran on the shared 256-CPU host with load `8.95 16.42 24.71 →
  47.24 35.15 30.35` (1 GiB) and `47.24 35.15 30.35 → 53.43 42.64 34.06`
  (4 GiB). W10 ran at load `37.20 → 37.82` / `37.82 → 36.07`; W4 ran at
  `6.68 → 26.98` / `24.20 → 23.84`. W13 `view_s` was ~20.7–21.2 s versus W4
  ~70.7–71.3 s and W10 ~81.3 s, so total/route wall comparisons include a
  different View/page-cache/load window and are not controlled hardware
  comparisons. The posting extent/peak and window reservation fields are
  algorithmic/placement results and are independent of pool/credit.
- The 1 GiB arm no longer shows the W10 wall regression, but encode is still
  above the W4 serial baseline (`152.08` vs `120.91` s, +25.8%) even though
  decode is lower (`71.92` vs `106.87` s, -32.7%) and refine is slightly lower
  (`224.56` vs `228.87` s). No controlled improvement claim is made for the
  1 GiB arm. The 4 GiB arm retains decode reduction (`21.83` vs `33.57` s,
  -35.0%) with encode near parity (`39.03` vs `38.28` s, +2.0%) and refine
  `61.47` vs `72.05` s (-14.7%).

## 5. Findings and limits

- **Fixed window removes the wave-wide posting-peak regression.** Posting
  peak is now +1.3% (1 GiB) and +5.0% (4 GiB) over the W4 serial-DFS baseline
  instead of W10's +51.4% / +23.4%, while logical plans, counters and full
  100 MB/1 GB container pins remain byte-exact. Window boundaries and extent
  placement remain deterministic across pool sizes, credit caps and extent
  credit limits.
- **Parallel decode gains are retained; 1 GiB encode remains above serial.**
  Encode still re-decodes and redistributes per parent window; wave/window
  batching does not add I/O parallelism and writes the same cumulative payload
  (`wchar` unchanged). The 1 GiB encode overhead is reported as measured, not
  claimed as an improvement.
- **Extent reservation remains explicit.** `PFP_ROUTE_EXTENT_CREDIT` bounds a
  window's destination reservation and refuses with `kind=extent_credit`; this
  is an optional private guard. `posting_cap` remains diagnostic-only.
- **Unchanged prototype limits.** Resident memfd fallback is still required
  for `posting_ram`-based `slots` parity; the one-digit-per-pass tree, band
  boundaries and `add_prefix` packing are kept exact; multiway/first-divergence
  partitioning, paged directory and bounded active-window work are deferred.
  No 100 GB or full 10 GB end-to-end result is claimed.

## 6. Next step

1. Measure smaller fixed windows (e.g. 4) or a compaction/free-list policy on
   the 1/4 GiB 10 GB arms if closer posting extent/encode parity is needed.
2. Implement bounded first-divergence lookahead for heavy parents (NEXT_STEP
   §1 of the W10 receipt) and the paged immutable plan/directory work
   (NEXT_STEP §2) before larger rungs.
3. Re-run matched-load 10 GB arms and full end-to-end qualification after those
   changes; no one-day/Pile performance claim follows from this prototype.
